# app/files/storage.py
# Files are stored in PostgreSQL (uploaded_files.file_data). Only key generation remains here.

import uuid


def new_key() -> str:
    return uuid.uuid4().hex