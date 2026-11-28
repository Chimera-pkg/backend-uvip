import httpx
import asyncio
import os
from uuid import UUID
from fastapi import BackgroundTasks
from app.db.database import SessionLocal
from app.db.models import StreetPhoto, SegmentationResult, PerceptionPrediction, VideoOutputSegmentation, Project
from app.db.enums import ProcessingStatus
from typing import Optional

async def process_photo_with_ai_task(photo_id: UUID, file_path: str, project_id: Optional[UUID] = None, street_name: Optional[str] = None):
    """
    Fungsi worker yang berjalan di background untuk memanggil API AI
    dan menyimpan hasilnya ke database.
    """
    db = SessionLocal() # Buka session DB baru khusus untuk background task
    try:
        # 1. Update status foto menjadi processing
        photo = db.query(StreetPhoto).filter(StreetPhoto.id == photo_id).first()
        if not photo:
            return
        
        photo.processing_status = ProcessingStatus.SEGMENTING
        db.commit()

        # 2. Panggil API AI
        # ai_url = "http://80.241.214.39:8002/ai/process"
        ai_url = "https://auctions-chemicals-latitude-typing.trycloudflare.com/ai/process"
        
        async with httpx.AsyncClient(timeout=120.0) as client: # Timeout 2 menit untuk proses AI
            with open(file_path, "rb") as f:
                # Siapkan file dan payload
                files = {"file": (os.path.basename(file_path), f, "image/jpeg")}
                data = {"photo_id": str(photo_id)}
                
                # Eksekusi POST request
                response = await client.post(ai_url, data=data, files=files)
                
        response.raise_for_status()
        result = response.json()

        # 3. Insert Data Segmentation Result
        seg_data = result.get("segmentation_results", {})
        metric_source = result.get("metrics_source", {})
        pct_by_class = metric_source.get("pct_by_class", {})

        segmentation = SegmentationResult(
            photo_id=photo_id,
            model_name="AI-Pipeline-V1",
            green_coverage_pct=seg_data.get("green_coverage_pct", 0),
            building_coverage_pct=seg_data.get("building_coverage_pct", 0),
            walkability_ratio=seg_data.get("walkability_ratio", 0),
            visual_clutter_index=seg_data.get("visual_clutter_index", 0),
            sky_visibility_pct=seg_data.get("sky_visibility_pct", 0),
            segmentation_url=result.get("segmentation_url", ""),
            privacy_masked_url=result.get("privacy_masked_url", ""),
            segmentation_overlay_url=result.get("segmentation_overlay_url", ""),
            original_image_url=result.get("original_image_url", ""),
            result_url=result.get("result_url", ""),

            road_pct = pct_by_class.get("road", 0),
            sidewalk_pct = pct_by_class.get("sidewalk", 0),
            building_pct = pct_by_class.get("building", 0),
            street_furniture_pct = pct_by_class.get("street_furniture", 0),
            signage_pct = pct_by_class.get("signage", 0),
            traffic_sign_pct = pct_by_class.get("traffic_sign", 0),
            vegetation_pct = pct_by_class.get("vegetation", 0),
            other = pct_by_class.get("other", 0),
            sky_pct = pct_by_class.get("sky", 0),
            pedestrian_pct = pct_by_class.get("pedestrian", 0),
            vehicle_pct = pct_by_class.get("vehicle", 0)
        )
        db.add(segmentation)
        db.flush() # Flush agar segmentation.id ter-generate untuk tabel child

        # 4. Insert Data Perception Prediction
        perc_data = result.get("perception_prediction", {})
        prediction = PerceptionPrediction(
            photo_id=photo_id,
            segmentation_id=segmentation.id, # Terhubung ke relasi segmentasi
            beauty_score=perc_data.get("beauty_score", 0),
            safety_score=perc_data.get("safety_score", 0),
            comfort_score=perc_data.get("comfort_score", 0),
            uvi_score=perc_data.get("uvi_score", 0)
        )
        db.add(prediction)

        # photo.privacy_masked = True if result.get("privacy_masked_url") else False
        # photo.processing_status = ProcessingStatus.COMPLETED
        db.commit()

        # tambahan advise
        try:
            llm_advice_url = "https://auctions-chemicals-latitude-typing.trycloudflare.com/llm/advise"
            
            # Menyesuaikan struktur form-data sesuai referensi gambar Postman kamu
            async with httpx.AsyncClient(timeout=90.0) as client:
                with open(file_path, "rb") as f:
                    files_payload = {"file": (os.path.basename(file_path), f, "image/jpeg")}
                    data_payload = {
                        "detail": "high"
                        # Tambahkan field form data lain jika diperlukan (scores, metrics, dll)
                    }
                    
                    llm_response = await client.post(llm_advice_url, data=data_payload, files=files_payload)
                    
                    if llm_response.status_code == 200:
                        llm_json_data = llm_response.json()
                        # Simpan full JSON response ke kolom baru
                        segmentation.llm_advice_response = llm_json_data
                        db.commit()
        except Exception as llm_err:
            # Jika LLM advise gagal, kita tangkap errornya tanpa menggagalkan proses utama segmentasi
            print(f"Warning: Gagal mengambil LLM advice: {str(llm_err)}")

        # 6. Tambahan Hit API BARU: /llm/generate
        try:
            llm_generate_url = "https://auctions-chemicals-latitude-typing.trycloudflare.com/llm/generate"
            
            # Mengambil nilai dari kolom hasil segmentasi (result_url dan original_image_url)
            generate_payload = {
                "result": segmentation.result_url or "",
                "photo_path": segmentation.original_image_url or "",
                "prompt": "",      # Kosongkan atau sesuaikan jika ada parameter prompt opsional
                "model": "gpt-image-2.5-flare-2026-09-08",
                "size": "",
                "count": ""
            }
            
            async with httpx.AsyncClient(timeout=90.0) as client:
                generate_response = await client.post(llm_generate_url, data=generate_payload)
                
                if generate_response.status_code == 200:
                    generate_json_data = generate_response.json()
                    # Simpan full JSON response ke kolom baru di tabel perception_predictions
                    prediction.llm_generate_response = generate_json_data
                    db.commit()
        except Exception as gen_err:
            print(f"Warning: Gagal mengambil LLM generate: {str(gen_err)}")

        # 7. Tambahan Hit API BARU: /llm/infographic (bergantung pada hasil /llm/generate)
        try:
            gen_data = prediction.llm_generate_response or {}

            generated_urls = gen_data.get("generated_image_urls")
            generated_path = (
                gen_data.get("generated_image_url")
                or (generated_urls[0] if isinstance(generated_urls, list) and generated_urls else "")
            )

            photo_path = (
                gen_data.get("raw_image_url")
                or gen_data.get("photo_path")
                or segmentation.original_image_url
                or ""
            )

            # Parse street_name berdasarkan koma terakhir -> location & city
            raw_street = (street_name or photo.street_name or "").strip()
            if "," in raw_street:
                location_part, city_part = raw_street.rsplit(",", 1)
                location_val = location_part.strip()
                city_val = city_part.strip()
            else:
                location_val = raw_street
                city_val = ""

            # Ambil nama project berdasarkan project_id
            target_project_id = project_id or photo.project_id
            project_name_val = ""
            if target_project_id:
                project = db.query(Project).filter(Project.id == target_project_id).first()
                if project and project.name:
                    project_name_val = project.name

            # Gunakan original_filename untuk label user (ganti ke str(photo_id) jika server AI pakai buat lookup)
            display_photo_id = photo.original_filename or str(photo_id)

            if generated_path and photo_path:
                llm_infographic_url = "https://auctions-chemicals-latitude-typing.trycloudflare.com/llm/infographic"
                infographic_payload = {
                    "photo_id": display_photo_id,
                    "city": city_val,
                    "project_name": project_name_val,
                    "photo_path": photo_path,
                    "heritage_status": "",
                    "generated_path": generated_path,
                    "location": location_val,
                    "urban_character": "",
                }

                # Timeout 120 detik karena proses LLM + render infografis bisa makan ~50 detik
                async with httpx.AsyncClient(timeout=120.0) as client:
                    infographic_response = await client.post(
                        llm_infographic_url,
                        data=infographic_payload,
                    )

                    if infographic_response.status_code == 200:
                        prediction.llm_infographic_response = infographic_response.json()
                        db.commit()
                    else:
                        print(f"Warning: /llm/infographic HTTP {infographic_response.status_code}: {infographic_response.text}")
            else:
                print("Warning: Skip /llm/infographic karena generated_path atau photo_path kosong.")
        except Exception as info_err:
            print(f"Warning: Gagal mengambil LLM infographic: {str(info_err)}")

        # 8. Update Status Foto Selesai
        photo.privacy_masked = True if result.get("privacy_masked_url") else False
        photo.processing_status = ProcessingStatus.COMPLETED
        db.commit()

    except Exception as e:
        # Tangani error jika AI gagal atau API down
        db.rollback()
        photo = db.query(StreetPhoto).filter(StreetPhoto.id == photo_id).first()
        if photo:
            photo.processing_status = ProcessingStatus.FAILED
            photo.error_message = f"AI Processing Error: {str(e)}"
            db.commit()
    finally:
        db.close() # Tutup koneksi DB agar tidak bocor

async def process_video_with_ai_task(video_id: UUID, file_path: str):
    """
    Worker background untuk mengunggah video ke server AI, melakukan polling 
    sampai selesai, dan menyimpan hasil akhirnya ke tabel video_outputs.
    """
    db = SessionLocal()
    try:
        # 1. Update status video menjadi sedang diproses
        video = db.query(StreetPhoto).filter(StreetPhoto.id == video_id).first()
        if not video:
            return
        
        video.processing_status = ProcessingStatus.SEGMENTING # atau status enum yang relevan
        db.commit()

        # ai_post_url = "http://80.241.214.39:8002/ai/process-video"
        ai_post_url = "https://auctions-chemicals-latitude-typing.trycloudflare.com/ai/process-video"
        
        # 2. POST Video ke AI
        # Menggunakan timeout yang agak panjang untuk antisipasi upload file besar ke server AI
        async with httpx.AsyncClient(timeout=300.0) as client:
            with open(file_path, "rb") as f:
                files = {"file": (os.path.basename(file_path), f, "video/mp4")}
                # Sesuaikan default fps & overlay_alpha jika diperlukan
                data = {
                    "photo_id": str(video_id),
                    "fps": "20.0", 
                    "overlay_alpha": "0.5"
                }
                
                post_response = await client.post(ai_post_url, data=data, files=files)
            
            post_response.raise_for_status()
            task_data = post_response.json()
            task_id = task_data.get("task_id")

            if not task_id:
                raise ValueError("Server AI tidak mengembalikan task_id")

            # 3. Polling API Result (Mengecek setiap 30 detik)
            # ai_result_url = f"http://80.241.214.39:8002/ai/process-video/result/{task_id}"
            ai_result_url = f"https://auctions-chemicals-latitude-typing.trycloudflare.com/ai/process-video/result/{task_id}"
            
            while True:
                result_response = await client.get(ai_result_url, timeout=30.0)
                
                if result_response.status_code == 202:
                    # Masih processing, tunggu 30 detik sebelum cek lagi
                    await asyncio.sleep(60)
                    continue
                elif result_response.status_code == 200:
                    # Proses selesai, keluar dari loop
                    final_data = result_response.json()
                    break
                else:
                    # Menangani error dari server AI
                    result_response.raise_for_status()

        # 4. Insert data hasil proses ke VideoOutputSegmentation
        video_info = final_data.get("video_info", {})
        
        video_output = VideoOutputSegmentation(
            photo_id=video_id,
            video_url=final_data.get("video_url", ""),
            fps=video_info.get("original_fps", 0.0),
            # frame_count=video_info.get("frame_count", 0.0),
            width=video_info.get("width", 0.0),
            height=video_info.get("height", 0.0),
            # duration_seconds=video_info.get("duration_seconds", 0.0),
            frames_processed=final_data.get("total_frames", 0.0),
            processing_time_ms=final_data.get("processing_time_ms", 0.0)
        )
        db.add(video_output)
        db.flush()

        seg_data = final_data.get("segmentation_results", {})
        metric_source = final_data.get("metrics_source", {})
        pct_by_class = metric_source.get("pct_by_class", {})

        segmentation = SegmentationResult(
            photo_id=video_id,
            model_name="AI-Pipeline-V1",
            green_coverage_pct=seg_data.get("green_coverage_pct", 0),
            building_coverage_pct=seg_data.get("building_coverage_pct", 0),
            walkability_ratio=seg_data.get("walkability_ratio", 0),
            visual_clutter_index=seg_data.get("visual_clutter_index", 0),
            sky_visibility_pct=seg_data.get("sky_visibility_pct", 0),

            road_pct = pct_by_class.get("road", 0),
            sidewalk_pct = pct_by_class.get("sidewalk", 0),
            building_pct = pct_by_class.get("building", 0),
            street_furniture_pct = pct_by_class.get("street_furniture", 0),
            signage_pct = pct_by_class.get("signage", 0),
            traffic_sign_pct = pct_by_class.get("traffic_sign", 0),
            vegetation_pct = pct_by_class.get("vegetation", 0),
            other = pct_by_class.get("other", 0),
            sky_pct = pct_by_class.get("sky", 0),
            pedestrian_pct = pct_by_class.get("pedestrian", 0),
            vehicle_pct = pct_by_class.get("vehicle", 0)
        )
        db.add(segmentation)
        db.flush() # Flush agar segmentation.id ter-generate untuk tabel child

        # 4. Insert Data Perception Prediction
        perc_data = final_data.get("perception_prediction", {})
        prediction = PerceptionPrediction(
            photo_id=video_id,
            segmentation_id=segmentation.id, # Terhubung ke relasi segmentasi
            beauty_score=perc_data.get("beauty_score", 0),
            safety_score=perc_data.get("safety_score", 0),
            comfort_score=perc_data.get("comfort_score", 0),
            uvi_score=perc_data.get("uvi_score", 0)
        )
        db.add(prediction)

        # 5. Update Status StreetPhoto menjadi selesai
        video.processing_status = ProcessingStatus.COMPLETED
        db.commit()

    except Exception as e:
        db.rollback()
        video = db.query(StreetPhoto).filter(StreetPhoto.id == video_id).first()
        if video:
            video.processing_status = ProcessingStatus.FAILED
            video.error_message = f"AI Video Error: {str(e)}"
            db.commit()
    finally:
        db.close()