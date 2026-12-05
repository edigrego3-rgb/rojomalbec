# modules/backup_manager.py
import io
import os
import zipfile
from datetime import datetime

import streamlit as st
from modules.data_manager import FILES, SHEET_NAME, get_connection

DRIVE_BACKUP_DIR = r"I:\Mi unidad\RojoMalbec_App\backup"


def get_backup_dir():
    """Usa el volumen persistente /app/data/backup en Docker, Drive en Windows o data/backup local."""
    if os.path.isdir("/app/data"):
        target = os.path.join("/app/data", "backup")
        os.makedirs(target, exist_ok=True)
        return target
    if os.path.exists(r"I:\Mi unidad\RojoMalbec_App"):
        os.makedirs(DRIVE_BACKUP_DIR, exist_ok=True)
        return DRIVE_BACKUP_DIR
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fallback = os.path.join(base_dir, "data", "backup")
    os.makedirs(fallback, exist_ok=True)
    return fallback


BACKUP_BASE_DIR = get_backup_dir()


def respaldo_local():
    """Guarda todas las tablas actuales en CSV dentro de la carpeta persistente con fecha."""
    try:
        folder_name = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        target_dir = os.path.join(get_backup_dir(), folder_name)
        os.makedirs(target_dir, exist_ok=True)

        for key in FILES.keys():
            if key in st.session_state:
                df = st.session_state[key]
                file_path = os.path.join(target_dir, f"{key}.csv")
                df.to_csv(file_path, index=False, encoding="utf-8-sig")

        return True, target_dir
    except Exception as e:
        return False, str(e)


def generar_backup_zip_bytes():
    """Empaqueta todas las tablas del ERP en un archivo .zip en memoria para descarga directa."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for key in FILES.keys():
            if key in st.session_state:
                csv_bytes = st.session_state[key].to_csv(index=False).encode("utf-8-sig")
                zf.writestr(f"{key}.csv", csv_bytes)
    buf.seek(0)
    return buf.getvalue()


def respaldo_drive():
    """Crea una copia del Spreadsheet 'RojoMalbec DB' en Google Drive."""
    gc = get_connection()
    if not gc:
        return False, "No hay conexión con Google Sheets."

    try:
        sh = gc.open(SHEET_NAME)
        new_name = f"{SHEET_NAME}_Backup_{datetime.now().strftime('%Y-%m-%d_%H-%M')}"
        gc.copy(sh.id, title=new_name)
        return True, new_name
    except Exception as e:
        return False, str(e)
