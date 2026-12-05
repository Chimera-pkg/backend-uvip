from fastapi import APIRouter, Depends, HTTPException, status, File, HTTPException, UploadFile
from sqlalchemy.orm import Session
from typing import List
import uuid
from uuid import UUID

from app.db.database import get_db
from app.db.models import User
from app.schemas.user import UserResponse, UserUpdate, ChangePassword, PaginatedUserResponse
from app.routers.auth import get_current_user
import os
from app.core.security import hash_password, verify_password

from math import ceil
from typing import Optional
from fastapi import Query
from sqlalchemy import or_

router = APIRouter(prefix="/users", tags=["Users"])

# read all
# @router.get("/", response_model=List[UserResponse])
# def get_all_users(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
#     return db.query(User).all()
@router.get("/", response_model=PaginatedUserResponse)
def get_all_users(
    page: int = Query(1, ge=1, description="Nomor halaman yang ingin diakses"),
    size: int = Query(10, ge=1, le=100, description="Jumlah data maksimal per halaman"),
    search: Optional[str] = Query(None, description="Cari user berdasarkan nama atau email"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    base_query = db.query(User)

    # Opsional: filter pencarian by name atau email
    if search:
        base_query = base_query.filter(
            or_(
                User.name.ilike(f"%{search}%"),
                User.email.ilike(f"%{search}%"),
            )
        )

    total_data = base_query.count()
    total_pages = ceil(total_data / size) if total_data > 0 else 1
    skip = (page - 1) * size

    users = (
        base_query
        .order_by(User.created_at.desc())  # Sesuaikan jika tidak ada kolom created_at, misal User.name.asc()
        .offset(skip)
        .limit(size)
        .all()
    )

    return {
        "total_data": total_data,
        "total_pages": total_pages,
        "current_page": page,
        "data": users,
    }

# read by id
@router.get("/{user_id}", response_model=UserResponse)
def get_user(user_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")
    return user

# update user
# @router.put("/{user_id}", response_model=UserResponse)
# def update_user(user_id: UUID, data: UserUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
#     user = db.query(User).filter(User.id == user_id).first()
#     if not user:
#         raise HTTPException(status_code=404, detail="User tidak ditemukan")
#     for key, val in data.model_dump(exclude_unset=True).items():
#         setattr(user, key, val)
#     db.commit()
#     db.refresh(user)
#     return user

# delete user
@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(user_id: UUID, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User tidak ditemukan")
    
    # user gaboleh hapus diri sendiri
    if user.id == current_user.id:
        raise HTTPException(status_code=400, detail="Tidak dapat menghapus akun sendiri yang sedang aktif")

    db.delete(user)
    db.commit()
    return None


# ADMIN ONLY: Deaktivasi Account User (is_active = False)
@router.patch("/{user_id}/deactivate", response_model=UserResponse)
def deactivate_user(
    user_id: UUID, 
    db: Session = Depends(get_db), 
    current_user: User = Depends(get_current_user)
):
    if current_user.role.value != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak! Hanya Admin yang dapat menonaktifkan akun user."
        )

    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="User tidak ditemukan"
        )

    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admin tidak dapat menonaktifkan akunnya sendiri yang sedang aktif."
        )

    target_user.is_active = False
    
    db.commit()
    db.refresh(target_user)
    
    return target_user

# ADMIN ONLY: Aktivasi Account User (is_active = True)
@router.patch("/{user_id}/activate", response_model=UserResponse)
def activate_user(
    user_id: UUID, 
    db: Session = Depends(get_db), 
    current_user: User = Depends(get_current_user)
):
    if current_user.role.value != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Akses ditolak! Hanya Admin yang dapat mengaktifkan akun user."
        )

    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, 
            detail="User tidak ditemukan"
        )

    if target_user.id == current_user.id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Admin tidak dapat mengaktifkan akunnya sendiri yang sedang aktif."
        )

    target_user.is_active = True
    
    db.commit()
    db.refresh(target_user)
    
    return target_user

# @router.patch("/me", response_model=UserResponse)
# def update_my_profile(
#     data: UserUpdate, 
#     db: Session = Depends(get_db), 
#     current_user: User = Depends(get_current_user)
# ):
#     """
#     Endpoint untuk user yang sedang login memperbarui datanya sendiri (username, email, name, dll).
#     """
#     update_data = data.model_dump(exclude_unset=True)

#     # Validasi unik email jika email ingin diubah
#     if "email" in update_data and update_data["email"] != current_user.email:
#         existing_email = db.query(User).filter(User.email == update_data["email"]).first()
#         if existing_email:
#             raise HTTPException(status_code=400, detail="Email sudah terdaftar oleh pengguna lain.")

#     # Validasi unik name jika name ingin diubah
#     # if "name" in update_data and update_data["name"] != current_user.name:
#     #     existing_name = db.query(User).filter(User.name == update_data["name"]).first()
#     #     if existing_name:
#     #         raise HTTPException(status_code=400, detail="name sudah digunakan oleh pengguna lain.")

#     # Terapkan perubahan secara dinamis
#     for key, val in update_data.items():
#         setattr(current_user, key, val)

#     db.commit()
#     db.refresh(current_user)
#     return current_user


# @router.patch("/me/password", status_code=status.HTTP_200_OK)
# def change_password(
#     payload: ChangePassword,
#     db: Session = Depends(get_db),
#     current_user: User = Depends(get_current_user)
# ):
#     """
#     Endpoint khusus untuk mengganti password user dengan memverifikasi password lama.
#     """
#     # 1. Gunakan current_user.password_hash (sesuai model User di auth.py)
#     if not verify_password(payload.old_password, current_user.password_hash):
#         raise HTTPException(
#             status_code=status.HTTP_400_BAD_REQUEST,
#             detail="Password lama salah."
#         )

#     # 2. Gunakan fungsi hash_password() dan simpan ke kolom password_hash
#     current_user.password_hash = hash_password(payload.new_password)
    
#     db.commit()

#     return {
#         "status": "success",
#         "message": "Password berhasil diubah"
#     }
def _resolve_target_user(
    db: Session,
    current_user: User,
    user_id: Optional[UUID] = None,
) -> tuple[User, bool]:
    """
    Mengembalikan (target_user, is_admin_updating_other).
    - Jika user_id kosong atau sama dengan current_user.id -> kondisi existing.
    - Jika user_id berbeda -> wajib role admin.
    """
    if user_id is None or user_id == current_user.id:
        return current_user, False

    # Aman dipakai baik jika current_user.role bertipe Enum maupun String
    role_val = (
        current_user.role.value
        if hasattr(current_user.role, "value")
        else str(current_user.role or "")
    )
    if role_val.lower() != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Hanya admin yang dapat mengubah data pengguna lain.",
        )

    target_user = db.query(User).filter(User.id == user_id).first()
    if not target_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User dengan ID '{user_id}' tidak ditemukan.",
        )

    return target_user, True


@router.patch("/me", response_model=UserResponse)
def update_my_profile(
    data: UserUpdate,
    user_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Memperbarui profil sendiri, atau profil user lain jika admin mengirimkan query param user_id.
    """
    target_user, is_admin_override = _resolve_target_user(db, current_user, user_id)
    update_data = data.model_dump(exclude_unset=True)

    # Pengaman: jika schema UserUpdate punya field 'role', cegah non-admin menaikkan role sendiri
    if "role" in update_data and not is_admin_override:
        role_val = (
            current_user.role.value
            if hasattr(current_user.role, "value")
            else str(current_user.role or "")
        )
        if role_val.lower() != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Anda tidak memiliki izin untuk mengubah role.",
            )

    # Validasi unik email dibandingkan terhadap target_user.email
    if "email" in update_data and update_data["email"] != target_user.email:
        existing_email = db.query(User).filter(User.email == update_data["email"]).first()
        if existing_email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email sudah terdaftar oleh pengguna lain.",
            )

    for key, val in update_data.items():
        setattr(target_user, key, val)

    db.commit()
    db.refresh(target_user)
    return target_user


@router.patch("/me/password", status_code=status.HTTP_200_OK)
def change_password(
    payload: ChangePassword,
    user_id: Optional[UUID] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Mengganti password sendiri (wajib old_password), atau mereset password user lain jika role admin (tanpa old_password).
    """
    target_user, is_admin_override = _resolve_target_user(db, current_user, user_id)

    # Verifikasi old_password hanya wajib jika user mengubah passwordnya sendiri
    if not is_admin_override:
        if not payload.old_password or not verify_password(payload.old_password, target_user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Password lama salah.",
            )

    target_user.password_hash = hash_password(payload.new_password)
    db.commit()

    return {
        "status": "success",
        "message": "Password berhasil diubah",
    }

PROFILE_UPLOAD_DIR = "uploads/profiles"
os.makedirs(PROFILE_UPLOAD_DIR, exist_ok=True)

@router.patch("/me/avatar", status_code=status.HTTP_200_OK)
async def update_profile_avatar(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Endpoint untuk mengunggah atau memperbarui foto profil user yang sedang login.
    """
    # 1. Validasi Format File Gambar
    allowed_extensions = {".jpg", ".jpeg", ".png", ".webp"}
    file_ext = os.path.splitext(file.filename)[1].lower()
    if file_ext not in allowed_extensions:
        raise HTTPException(
            status_code=400, 
            detail="Format file tidak didukung! Gunakan .jpg, .jpeg, .png, atau .webp"
        )

    # 2. Hapus foto profil lama jika ada (opsional, agar storage server tidak penuh sampah)
    if current_user.profile_file_path and os.path.exists(current_user.profile_file_path):
        try:
            os.remove(current_user.profile_file_path)
        except Exception:
            pass # Lewati jika file lama gagal dihapus

    # 3. Buat nama file unik menggunakan UUID user / random UUID
    saved_filename = f"user_{current_user.id}_{uuid.uuid4()}{file_ext}"
    relative_file_path = os.path.join(PROFILE_UPLOAD_DIR, saved_filename).replace("\\", "/")

    # 4. Simpan file fisik ke server
    try:
        contents = await file.read()
        with open(relative_file_path, "wb") as f:
            f.write(contents)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Gagal menyimpan file foto profil: {str(e)}")

    # 5. Update record database pada user yang sedang login
    current_user.profile_filename = file.filename
    current_user.profile_file_path = relative_file_path
    
    db.commit()
    db.refresh(current_user)

    return {
        "status": "success",
        "message": "Foto profil berhasil diperbarui",
        "profile_filename": current_user.profile_filename,
        "profile_file_path": current_user.profile_file_path
    }