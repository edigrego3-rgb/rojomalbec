# views/seguridad.py
import os
from datetime import datetime

import streamlit as st
from modules.backup_manager import (
    generar_backup_zip_bytes,
    get_backup_dir,
    respaldo_drive,
    respaldo_local,
)


def render_seguridad_tab():
    st.subheader("🛡️ Centro de Seguridad y Respaldos")
    st.info("Asegurá tu información en el volumen persistente del servidor, en Google Drive o descargando una copia .zip.")

    col1, col2, col3 = st.columns(3)

    with col1:
        st.markdown("### 💾 Respaldo en Servidor")
        st.write("Guarda copias CSV de todas las tablas dentro del volumen persistente del ERP.")
        if st.button("🚀 Guardar Respaldo", use_container_width=True, key="seg_btn_local"):
            with st.spinner("Generando archivos de respaldo..."):
                success, result = respaldo_local()
                if success:
                    st.success("¡Respaldo guardado exitosamente!")
                    st.code(f"Carpeta: {result}")
                else:
                    st.error(f"Error en respaldo: {result}")

    with col2:
        st.markdown("### ⬇️ Descarga Directa (.zip)")
        st.write("Descargá todas las tablas en un único archivo .zip a tu PC o tablet.")
        zip_bytes = generar_backup_zip_bytes()
        st.download_button(
            label="📥 Descargar Backup Completo (.zip)",
            data=zip_bytes,
            file_name=f"RojoMalbec_Backup_{datetime.now().strftime('%Y%m%d_%H%M')}.zip",
            mime="application/zip",
            type="primary",
            use_container_width=True,
            key="seg_btn_zip",
        )

    with col3:
        st.markdown("### ☁️ Réplica en Google Drive")
        st.write("Crea una copia completa de 'RojoMalbec DB' en tu unidad de Google Drive.")
        if st.button("📤 Crear Copia en la Nube", use_container_width=True, key="seg_btn_drive"):
            with st.spinner("Comunicando con Google Drive..."):
                success, result = respaldo_drive()
                if success:
                    st.success("¡Réplica creada en Drive con éxito!")
                    st.info(f"Nombre del archivo: {result}")
                else:
                    st.error(f"Error en réplica de Drive: {result}")

    st.divider()

    backup_dir = get_backup_dir()
    st.markdown(f"### 📂 Historial de Respaldos (`{backup_dir}`)")
    try:
        if os.path.exists(backup_dir):
            registros = [d for d in os.listdir(backup_dir) if os.path.isdir(os.path.join(backup_dir, d))]
            registros.sort(reverse=True)
            if registros:
                for r in registros[:5]:
                    st.text(f"📁 {r}")
            else:
                st.write("No se encontraron carpetas de respaldo todavía.")
    except Exception:
        st.write("No se pudo leer el historial de carpetas.")
