# -*- coding: utf-8 -*-
"""
Módulo de gestión y renderizado del Vademécum Privado y Hojas de Cocina (POE).
Lee fichas técnicas (.docx) desde almacenamiento privado (sin exponer recetas en Git),
las vincula con RojoMalbec DB y genera vistas interactivas, PDF A4 de planta y HTML offline.
"""
import html
import io
import json
import os
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime

import pandas as pd

from modules.conversions import get_conversion_factor
from modules.data_manager import normalizar_nombre_clave

try:
    from fpdf import FPDF
except ImportError:
    FPDF = None


# Rutas posibles de las fichas .docx según entorno (VPS Docker vs Windows local)
WINDOWS_DOCS_FALLBACK = r"C:\Users\Eduardo\Desktop\Notas Tecnicas Rojo Malbec"
NAMESPACES = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}

CATEGORY_META = {
    "sales": {"label": "Sales de Autor", "emoji": "🧂", "orden": 0},
    "blends": {"label": "Blends & Sazonadores", "emoji": "🌿", "orden": 1},
    "pimientas": {"label": "Pimientas de Autor", "emoji": "🌶️", "orden": 2},
    "tes": {"label": "Tés & Infusiones", "emoji": "🍵", "orden": 3},
}

STATUS_META = {
    "activa": {"label": "Activa en ERP", "badge": "Activa ERP", "orden": 0},
    "solo_ficha": {"label": "Solo Ficha / Sin alta ERP", "badge": "Solo Ficha / Sin alta ERP", "orden": 1},
    "archivada": {"label": "Archivada / Discontinuada", "badge": "Archivada", "orden": 2},
}

CATEGORY_MAP = {
    "ficha_sal_": "sales",
    "ft_sal_": "sales",
    "sal_negra": "sales",
    "sal_british": "sales",
    "sal_svaneti": "sales",
    "poulet_roti": "sales",
    "sal_malbec": "sales",
    "sal_limon": "sales",
    "sal_desierto": "sales",
    "rm_sal_": "sales",
    "ficha_pimienta_": "pimientas",
    "pimienta_": "pimientas",
    "ficha_te_": "tes",
    "ficha_rooibos": "tes",
    "ficha_karak": "tes",
    "ficha_blend_puerh": "tes",
    "puerh": "tes",
    "chenpi": "tes",
    "cacao_zest": "tes",
    "gluhwein": "blends",
    "khmeli": "blends",
    "quatre_epices": "blends",
    "pesto": "blends",
    "dip_ranch": "blends",
    "tomate_y_puerro": "blends",
    "caldo_de_autor": "blends",
    "dry_hot_honey": "blends",
    "criolla": "blends",
    "barbacoa": "blends",
    "nanami": "blends",
    "panch": "blends",
    "zaatar": "blends",
    "advieh": "blends",
    "tandoori": "blends",
    "vadouvan": "blends",
    "jerk": "blends",
    "espana": "blends",
    "mole": "blends",
    "sloppy": "blends",
    "ajo_": "blends",
}

SOLO_FICHA_FILES = {"ft_cacao_zest_autor.docx"}
ARCHIVADAS_FILES = {"ficha_sal_malbec.docx"}

# Pistas explícitas para vincular cada archivo .docx con el nombre exacto de la receta en RojoMalbec DB
DOC_TO_ERP_HINTS = {
    "ficha_ajo_hierbas_v2.0.docx": "ajo a las hierbas",
    "ficha_barbacoa_umami_v3.0.docx": "bbq rojo malbec",
    "ficha_blend_puerh_chenpi_v2.docx": "te pu erh rojo malbec",
    "ficha_criolla_deshidratada_v2.0.docx": "criolla deshidratada",
    "ficha_jerk_jamaica_v1.0.docx": "jerk jamaica",
    "ficha_karak_chai_v2.0.docx": "te karak",
    "ficha_khmeli_suneli_v1.0.docx": "khmeli suneli",
    "ficha_nanami_togarashi_v2.0.docx": "nanami togarashi",
    "ficha_panch_phoron.docx": "panch phoron",
    "ficha_pimienta_negra_de_autor.docx": "pimienta negra de autor",
    "ficha_pimienta_roja_y_larga.docx": "pimienta roja y pimienta larga",
    "ficha_rooibos_ambar.docx": "rooibos ambar africano",
    "ficha_sal_del_desierto_v1.0.docx": "sal del desierto",
    "ficha_sal_limon_chile_v2.0.docx": "sal de limon y chile",
    "ficha_sal_malbec.docx": "sal al malbec",
    "ficha_sloppy_joe_v2.0.docx": "sloppy joe",
    "ficha_tecnica_dry_hot_honey_v5_definitiva.docx": "dry hot honey",
    "ficha_tecnica_erp_advieh_persa_v2_rojo_malbec.docx": "advieh persa",
    "ficha_tecnica_erp_dip_ranch_r60_v4_2_definitiva.docx": "dip ranch",
    "ficha_tecnica_erp_gluhwein_v2_rojo_malbec.docx": "gluhwein",
    "ficha_tecnica_erp_sal_british_v2_rojo_malbec.docx": "sal british",
    "ficha_tecnica_erp_tandoori_masala_v2_rojo_malbec.docx": "tandoori masala",
    "ficha_tecnica_espana_profunda_.docx": "espana profunda",
    "ficha_te_verde_zoco.docx": "te verde del zoco",
    "ficha_zaatar_palestino_v2.0.docx": "zaatar",
    "ft_cacao_zest_autor.docx": "cacao",
    "ft_caldo_de_autor.docx": "caldo de autor",
    "ft_mole_mexicano_v2.0.docx": "mole mexicano",
    "ft_pimienta_verde_autor_20260915_2049.docx": "pimienta verde de autor",
    "ft_poulet_roti_v2_1_definitiva.docx": "poulet roti",
    "ft_sal_malbec_te_ahumado.docx": "sal al malbec y te ahumado",
    "ft_sal_negra_hawaiana.docx": "sal negra tipo hawaiana",
    "ft_tomate_y_puerro_blend_de_autor.docx": "tomate y puerro",
    "ft_vadouvan_de_autor.docx": "vadouvan",
    "quatre_epices_ficha_tecnica_v3_erp.docx": "quatre epices",
    "rm_sal_svaneti_fichatecnica_v3.0.docx": "sal svanetian",
    "rojo_malbec_r55_ficha_tecnica_v3.0.docx": "pesto siciliano con pistacho",
}

# Stopwords descriptivas al cruzar ingredientes técnicos (.docx) contra Materia Prima (ERP)
STOPWORDS_MP = {
    "de", "del", "la", "el", "y", "en", "con", "sin", "al", "a",
    "en", "molida", "molido", "grano", "entera", "entero", "en", "polvo",
    "escamas", "escama", "quebrada", "quebrado", "tostado", "tostada",
    "fina", "fino", "gruesa", "grueso", "deshidratada", "deshidratado",
    "puro", "pura", "natural", "extra", "calidad", "tipo", "autor",
}


def get_vademecum_docs_dir():
    """Devuelve el directorio privado donde residen los archivos .docx del Vademécum."""
    env_dir = os.environ.get("VADEMECUM_DOCS_DIR", "").strip()
    if env_dir:
        os.makedirs(env_dir, exist_ok=True)
        return env_dir

    # En producción Docker (/app/data es volumen persistente erp_data)
    docker_data = "/app/data"
    if os.path.isdir(docker_data):
        target = os.path.join(docker_data, "vademecum_docs")
        os.makedirs(target, exist_ok=True)
        return target

    # En Windows local de desarrollo
    if os.path.isdir(WINDOWS_DOCS_FALLBACK):
        return WINDOWS_DOCS_FALLBACK

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    fallback_local = os.path.join(base_dir, "data", "vademecum_docs")
    os.makedirs(fallback_local, exist_ok=True)
    return fallback_local


def _get_logo_path():
    """Localiza el logo oficial de Rojo Malbec dentro del paquete ERP."""
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidate = os.path.join(base_dir, "assets", "logo_rojo_malbec.jpg")
    return candidate if os.path.exists(candidate) else None


def _clean_pdf_text(text):
    """Sanitiza caracteres fuera de latin-1 para evitar errores de render en fpdf2."""
    if text is None:
        return ""
    s = str(text)
    replacements = {
        "ō": "o", "Ō": "O", "ū": "u", "Ū": "U",
        "–": "-", "—": "-", "‑": "-", "−": "-",
        "‘": "'", "’": "'", "“": '"', "”": '"',
        "•": "-", "·": "-", "●": "-", "▪": "-",
        "⚠": "[!]", "⚠️": "[!]", "✔": "[OK]", "✓": "[OK]",
        "✕": "[X]", "✖": "[X]", "→": "->", "←": "<-",
        "≈": "~", "≥": ">=", "≤": "<=", "×": "x",
        "œ": "oe", "Œ": "OE", "€": "EUR", "…": "...",
    }
    for bad, good in replacements.items():
        s = s.replace(bad, good)
    # Quitar espacios de control / saltos rarísimos preservando tildes castellanas
    s = s.replace("\r", " ").replace("\t", " ")
    return s.encode("latin-1", "replace").decode("latin-1")


def categorize_recipe(filename, extracted_name):
    """Clasifica cada ficha en una de las 4 líneas comerciales: sales, blends, pimientas o tes."""
    fn_l = str(filename).lower()
    nm_l = str(extracted_name).lower()

    for key, cat_val in CATEGORY_MAP.items():
        if key in fn_l:
            return cat_val

    if "pimienta" in fn_l or "pimienta" in nm_l:
        return "pimientas"
    if any(x in nm_l for x in [
        "sal de ", "sal marina", "sal al ", "sal british", "sal negra",
        "sal del desierto", "poulet", "svaneti", "esvanetian",
    ]):
        return "sales"
    if (
        any(x in nm_l for x in ["karak", "chai", "rooibos", "pu-erh", "zoco", "cacao & zest", "cacao and zest"])
        or (
            re.search(r"\b(té|te)\b", nm_l)
            and not any(x in nm_l for x in ["picante", "caliente", "tomate", "diente", "chocolate", "vino"])
        )
    ):
        return "tes"
    return "blends"


def parse_number(val_str):
    """Convierte cadenas numéricas con formato latino/anglosajón a float."""
    if not val_str:
        return 0.0
    match = re.search(r"([0-9.,]+)", str(val_str))
    if not match:
        return 0.0
    cleaned = match.group(1).rstrip(".,")
    if not cleaned:
        return 0.0
    if "." in cleaned and "," in cleaned:
        dot_pos = cleaned.rfind(".")
        comma_pos = cleaned.rfind(",")
        if dot_pos > comma_pos:
            cleaned = cleaned.replace(",", "")
        else:
            cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        sep = "." if "." in cleaned else ","
        parts = cleaned.split(sep)
        if len(parts) == 2:
            if len(parts[1]) == 3:
                cleaned = cleaned.replace(sep, "")
            else:
                cleaned = cleaned.replace(sep, ".")
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def parse_docx(file_path):
    """Lee word/document.xml de un .docx y extrae párrafos y tablas en orden."""
    if not file_path or not os.path.exists(file_path):
        return None
    try:
        with zipfile.ZipFile(file_path) as docx:
            doc_xml = docx.read("word/document.xml")
            root = ET.fromstring(doc_xml)
            body = root.find("w:body", NAMESPACES)
            if body is None:
                return None
            elements = []
            for child in body:
                tag = child.tag
                if tag.endswith("p"):
                    text_parts = [(t.text or "") for t in child.findall(".//w:t", NAMESPACES)]
                    text = "".join(text_parts).strip()
                    if text:
                        elements.append({"type": "paragraph", "content": text})
                elif tag.endswith("tbl"):
                    table_data = []
                    for row in child.findall(".//w:tr", NAMESPACES):
                        row_data = []
                        for cell in row.findall(".//w:tc", NAMESPACES):
                            cell_parts = [(t.text or "") for t in cell.findall(".//w:t", NAMESPACES)]
                            row_data.append("".join(cell_parts).strip())
                        table_data.append(row_data)
                    if table_data:
                        elements.append({"type": "table", "content": table_data})
            return elements
    except Exception:
        return None


def extract_recipe_details(elements, filename, file_path=None):
    """Extrae metadatos, fórmula porcentual, alérgenos y secciones POE desde los elementos XML."""
    mod_date = ""
    if file_path and os.path.exists(file_path):
        mod_ts = os.path.getmtime(file_path)
        mod_date = datetime.fromtimestamp(mod_ts).strftime("%d/%m/%Y %H:%M")

    recipe = {
        "id": filename.replace(".docx", ""),
        "filename": filename,
        "name": "",
        "tagline": "",
        "botanicals": "",
        "allergens": "",
        "category": "blends",
        "erp_status": "activa",
        "formula": [],
        "batch_size": 1000.0,
        "sections": [],
        "mod_date": mod_date,
    }

    paragraphs = [e for e in elements if e["type"] == "paragraph"]
    tables = [e for e in elements if e["type"] == "table"]

    # 1. Nombre de la ficha
    extracted_name = ""
    for tbl in tables:
        for row in tbl["content"]:
            if len(row) >= 2:
                col0 = row[0].upper().strip()
                if "NOMBRE" in col0 and not any(x in col0 for x in ["ARCHIVO", "EMPRESA", "RESPONSABLE"]):
                    cand = re.sub(r"^[•\-\*]\s*", "", row[1].strip())
                    if len(cand) > 2 and cand.upper().strip() != "ROJO MALBEC" and not cand.startswith("1."):
                        extracted_name = cand
                        break
        if extracted_name:
            break

    if not extracted_name:
        for p in paragraphs[:6]:
            for line in [l.strip() for l in p["content"].split("\n") if l.strip()]:
                u = line.upper()
                if ("ROJO MALBEC" in u and len(line) < 35) or u.startswith("1.") or u.startswith("2.") or u.startswith("FICHA T"):
                    continue
                if len(line) >= 3:
                    extracted_name = line
                    break
            if extracted_name:
                break

    if not extracted_name:
        extracted_name = (
            filename.replace(".docx", "")
            .replace("ficha_", "")
            .replace("Ficha_", "")
            .replace("FT_", "")
            .replace("_", " ")
            .strip()
            .title()
        )
    recipe["name"] = extracted_name

    # Tagline y perfil botánico
    for p in paragraphs[:6]:
        for line in [l.strip() for l in p["content"].split("\n") if l.strip()]:
            if line != extracted_name and "ROJO MALBEC" not in line.upper() and not line.startswith("1."):
                if not recipe["tagline"] and len(line) > 5:
                    recipe["tagline"] = line
                elif not recipe["botanicals"] and len(line) > 5 and line != recipe["tagline"]:
                    recipe["botanicals"] = line

    # 2. Categoría y estado comercial inicial
    fn_l = filename.lower()
    recipe["category"] = categorize_recipe(filename, extracted_name)
    if fn_l in SOLO_FICHA_FILES:
        recipe["erp_status"] = "solo_ficha"
    elif fn_l in ARCHIVADAS_FILES:
        recipe["erp_status"] = "archivada"
    else:
        recipe["erp_status"] = "activa"

    # 3. Alérgenos
    for p in paragraphs:
        pc = p["content"].upper()
        if ("ALÉRGENO" in pc or "ALERGENO" in pc or "CONTIENE" in pc or "⚠" in pc) and len(p["content"]) < 250:
            recipe["allergens"] = p["content"].strip()
            break

    # 4. Tablas de fórmula
    formula_tables = []
    formula_table_refs = []
    for tbl in tables:
        if not tbl["content"] or not tbl["content"][0]:
            continue
        headers = [c.upper() for c in tbl["content"][0]]
        is_ing_col = any(any(x in h for x in ["INGREDIENTE", "SEMILLA", "ESPECIA", "COMPONENTE"]) for h in headers)
        is_qty_col = any(any(x in h for x in ["GRAMOS", "PESO", "CANTIDAD", "ML", "VOLUMEN", "MASA"]) for h in headers)
        if is_ing_col and is_qty_col:
            formula_tables.append(tbl["content"])
            formula_table_refs.append(tbl["content"])

    if formula_tables:
        all_temp_rows = []
        last_batch_size = 0.0

        for tbl_idx, ftable in enumerate(formula_tables):
            headers = [h.upper() for h in ftable[0]]
            ing_col = gram_col = pct_col = fun_col = -1

            for idx, h in enumerate(headers):
                if any(x in h for x in ["INGREDIENTE", "SEMILLA", "ESPECIA", "COMPONENTE"]):
                    ing_col = idx
                elif any(x in h for x in ["GRAMOS", "PESO", "CANTIDAD", "ML", "VOLUMEN", "MASA"]):
                    gram_col = idx
                elif "%" in h or "PORCENTAJE" in h:
                    pct_col = idx
                elif any(x in h for x in ["FUNCIÓN", "FUNCION", "ROL", "ESTADO"]):
                    fun_col = idx

            if ing_col == -1 or gram_col == -1:
                continue

            if len(formula_tables) > 1:
                phase_name = f"FASE {tbl_idx + 1}"
                for el in elements:
                    if el["type"] == "paragraph" and f"FASE {tbl_idx + 1}" in el["content"].upper():
                        phase_name = el["content"].split("\n")[0][:60]
                        break
                all_temp_rows.append({"type": "divider", "name": phase_name})

            for row in ftable[1:]:
                if not row:
                    continue
                first_cell = row[0].strip()
                is_divider = first_cell and (
                    len(row) == 1
                    or all(c.strip() == "" for c in row[1:])
                    or all(c.strip() == first_cell for c in row[1:])
                )
                if is_divider:
                    all_temp_rows.append({"type": "divider", "name": first_cell})
                    continue
                if len(row) <= max(ing_col, gram_col):
                    continue

                name = row[ing_col].strip()
                grams_str = row[gram_col].strip()
                if not name:
                    continue

                grams = parse_number(grams_str)
                if "TOTAL" in name.upper() or "TOTAL" in grams_str.upper():
                    parsed_batch = 0.0
                    for cell in row[1:]:
                        cell_clean = cell.strip()
                        if "%" in cell_clean:
                            continue
                        val = parse_number(cell_clean)
                        if val > 0:
                            parsed_batch = val
                            if val >= 100:
                                break
                    if parsed_batch > last_batch_size:
                        last_batch_size = parsed_batch
                    continue

                pct = parse_number(row[pct_col]) if (pct_col != -1 and pct_col < len(row)) else 0.0
                func = row[fun_col].strip() if (fun_col != -1 and fun_col < len(row)) else ""
                unit = "ml" if "ml" in grams_str.lower() else "g"

                all_temp_rows.append({
                    "type": "ingredient",
                    "name": name,
                    "grams": grams,
                    "unit": unit,
                    "pct": pct,
                    "func": func,
                })

        sum_grams = sum(r["grams"] for r in all_temp_rows if r["type"] == "ingredient")
        if last_batch_size > 0:
            recipe["batch_size"] = last_batch_size
        elif sum_grams > 0:
            recipe["batch_size"] = sum_grams
        else:
            recipe["batch_size"] = 1000.0

        denom = sum_grams if sum_grams > 0 else recipe["batch_size"]
        for r in all_temp_rows:
            if r["type"] == "ingredient" and r["pct"] == 0.0 and denom > 0:
                r["pct"] = round((r["grams"] / denom) * 100.0, 2)
            recipe["formula"].append(r)

    # 5. Secciones narrativas y tablas POE
    current_section = None
    for element in elements:
        if element["type"] == "paragraph":
            text = element["content"]
            match = re.match(r"^([0-9]+)\.\s+(.*)", text)
            if match and len(text) < 100 and ":" not in text[:45]:
                sec_num, sec_name = match.group(1), match.group(2)
                if "FÓRMULA" in sec_name.upper() or "FORMULA" in sec_name.upper():
                    current_section = None
                else:
                    current_section = {"title": f"{sec_num}. {sec_name}", "content": []}
                    recipe["sections"].append(current_section)
            elif current_section is not None:
                current_section["content"].append({"type": "p", "text": text})
        elif element["type"] == "table":
            if any(element["content"] == ft for ft in formula_table_refs):
                continue
            if current_section is not None:
                current_section["content"].append({"type": "table", "data": element["content"]})

    return recipe


def cargar_fichas_vademecum(docs_dir=None):
    """Escanea y parsea todas las fichas .docx disponibles, ordenadas por estado y categoría."""
    target_dir = docs_dir or get_vademecum_docs_dir()
    if not os.path.isdir(target_dir):
        return []

    recipes = []
    for filename in sorted(os.listdir(target_dir)):
        if not filename.lower().endswith(".docx") or filename.startswith("~$"):
            continue
        file_path = os.path.join(target_dir, filename)
        elements = parse_docx(file_path)
        if not elements:
            continue
        recipe = extract_recipe_details(elements, filename, file_path)
        if recipe and recipe.get("name"):
            recipes.append(recipe)

    recipes.sort(
        key=lambda r: (
            STATUS_META.get(r.get("erp_status", "activa"), {}).get("orden", 9),
            CATEGORY_META.get(r.get("category", "blends"), {}).get("orden", 9),
            r.get("name", "").lower(),
        )
    )
    return recipes


def guardar_docx_vademecum(uploaded_file, docs_dir=None):
    """Guarda de forma segura un archivo .docx subido desde la UI del ERP."""
    target_dir = docs_dir or get_vademecum_docs_dir()
    os.makedirs(target_dir, exist_ok=True)

    safe_name = os.path.basename(str(getattr(uploaded_file, "name", ""))).strip()
    safe_name = re.sub(r"[^A-Za-z0-9._\-]", "_", safe_name)
    if not safe_name.lower().endswith(".docx") or safe_name.startswith("~$"):
        raise ValueError("El archivo debe tener extensión .docx válida.")

    raw_bytes = uploaded_file.getvalue()
    if not zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        raise ValueError("El archivo seleccionado no es un documento Word (.docx) válido.")

    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("El archivo .docx no contiene un cuerpo de documento legible.")

    dest_path = os.path.join(target_dir, safe_name)
    with open(dest_path, "wb") as f:
        f.write(raw_bytes)
    return dest_path


def _norm_match(texto):
    """Normaliza signos de puntuación y acentos para comparar nombres entre fichas y ERP."""
    clean = re.sub(r"[:\-_/.,()]+", " ", str(texto or ""))
    return normalizar_nombre_clave(clean)


def _es_receta_archivada(row):
    val = str(row.get("Archivada", "")).strip().lower()
    return val in {"true", "1", "si", "sí", "verdadero"}


def vincular_receta_erp(recipe, df_r):
    """Vincula la ficha técnica .docx con su fila correspondiente en la hoja Recetas de RojoMalbec DB."""
    status_default = recipe.get("erp_status", "activa")
    info_base = {
        "matched": False,
        "id_receta": None,
        "nombre_erp": "",
        "codigo": "",
        "gramaje_venta": 0.0,
        "base_g": float(recipe.get("batch_size") or 1000.0),
        "archivada": status_default == "archivada",
        "estado_key": status_default,
        "estado_label": STATUS_META.get(status_default, {}).get("badge", "Activa ERP"),
    }

    if df_r is None or df_r.empty or status_default == "solo_ficha":
        return info_base

    fn_l = str(recipe.get("filename", "")).lower()
    hint = DOC_TO_ERP_HINTS.get(fn_l, "")
    norm_hint = _norm_match(hint)
    norm_doc_name = _norm_match(recipe.get("name", ""))

    # Construir índice normalizado de filas de ERP
    candidatos = []
    for _, row in df_r.iterrows():
        nom_erp = str(row.get("Nombre", "")).strip()
        norm_erp = _norm_match(nom_erp)
        arch = _es_receta_archivada(row)
        score = 0
        if norm_hint:
            if norm_erp == norm_hint:
                score = 100
            elif norm_hint in norm_erp or norm_erp in norm_hint:
                score = 80
        if score == 0 and norm_doc_name:
            if norm_erp == norm_doc_name:
                score = 90
            elif norm_erp and (norm_erp in norm_doc_name or norm_doc_name in norm_erp):
                score = 60

        if score > 0:
            # Preferir activas sobre archivadas, salvo que la ficha misma sea archivada
            pref_arch = (1 if arch else 0) if status_default != "archivada" else (0 if arch else 1)
            candidatos.append((score, -pref_arch, len(norm_erp), row))

    if not candidatos:
        return info_base

    candidatos.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
    best = candidatos[0][3]

    arch = _es_receta_archivada(best)
    if status_default == "solo_ficha":
        estado_key = "solo_ficha"
    elif arch:
        estado_key = "archivada"
    else:
        estado_key = "activa"

    gv_raw = pd.to_numeric(best.get("Gramaje_Venta", 0.0), errors="coerce")
    bg_raw = pd.to_numeric(best.get("Base_g", 1000.0), errors="coerce")
    cod_raw = str(best.get("Codigo", "")).strip()
    if cod_raw.lower() == "nan":
        cod_raw = ""

    return {
        "matched": True,
        "id_receta": best.get("Id"),
        "nombre_erp": str(best.get("Nombre", "")).strip(),
        "codigo": cod_raw,
        "gramaje_venta": float(gv_raw) if pd.notnull(gv_raw) and gv_raw > 0 else 0.0,
        "base_g": float(bg_raw) if pd.notnull(bg_raw) and bg_raw > 0 else 1000.0,
        "archivada": arch,
        "estado_key": estado_key,
        "estado_label": STATUS_META.get(estado_key, {}).get("badge", "Activa ERP"),
    }


def _tokens_ingrediente(texto):
    """Extrae palabras significativas quitando aclaraciones entre paréntesis."""
    base = re.sub(r"\([^)]*\)", " ", str(texto or ""))
    norm = normalizar_nombre_clave(base)
    return [t for t in norm.split() if len(t) > 1 and t not in STOPWORDS_MP]


def _buscar_mp_en_stock(nombre_ing_doc, stock_rows):
    """Encuentra el ingrediente de stock MP más cercano al nombre técnico de la ficha."""
    if not stock_rows:
        return None

    sin_parentesis = re.sub(r"\([^)]*\)", " ", str(nombre_ing_doc or ""))
    norm_full = normalizar_nombre_clave(nombre_ing_doc)
    norm_clean = normalizar_nombre_clave(sin_parentesis)

    # 1. Coincidencia exacta
    for row in stock_rows:
        if row["norm"] == norm_full or row["norm"] == norm_clean:
            return row

    # 2. Contención directa del nombre de stock en el texto del docx
    cont_matches = [r for r in stock_rows if len(r["norm"]) >= 4 and r["norm"] in norm_clean]
    if cont_matches:
        cont_matches.sort(key=lambda r: len(r["norm"]), reverse=True)
        return cont_matches[0]

    # 3. Coincidencia por tokens relevantes (umbral conservador para evitar falsos positivos)
    doc_tokens = set(_tokens_ingrediente(nombre_ing_doc))
    if not doc_tokens:
        return None

    mejor_row = None
    mejor_score = 0.0
    for r in stock_rows:
        erp_tokens = r["tokens"]
        if not erp_tokens:
            continue
        inter = doc_tokens & erp_tokens
        if not inter:
            continue
        # Exigir al menos la palabra principal en común y cobertura alta
        cov_erp = len(inter) / len(erp_tokens)
        cov_doc = len(inter) / len(doc_tokens)
        score = cov_erp * 0.65 + cov_doc * 0.35
        if cov_erp >= 0.6 and score > mejor_score:
            mejor_score = score
            mejor_row = r

    return mejor_row if mejor_score >= 0.55 else None


def cruzar_formula_con_stock(formula, batch_size, target_g, df_stock):
    """Escala la fórmula al tamaño objetivo (target_g) y la cruza con el stock MP actual."""
    base_g = float(batch_size) if batch_size and float(batch_size) > 0 else 1000.0
    factor = float(target_g) / base_g

    stock_rows = []
    if df_stock is not None and not df_stock.empty:
        for _, srow in df_stock.iterrows():
            nom = str(srow.get("Ingrediente", "")).strip()
            if not nom:
                continue
            norm_s = normalizar_nombre_clave(re.sub(r"\([^)]*\)", " ", nom))
            stock_rows.append({
                "ingrediente": nom,
                "norm": norm_s,
                "tokens": set(_tokens_ingrediente(nom)),
                "unidad_base": str(srow.get("Unidad_Base", "g")).strip().lower(),
                "stock_actual": float(pd.to_numeric(srow.get("Stock_Actual", 0.0), errors="coerce") or 0.0),
            })

    resultado = []
    for item in formula:
        if item.get("type") == "divider":
            resultado.append({"type": "divider", "name": item.get("name", "")})
            continue

        unit = item.get("unit", "g")
        grams_base = float(item.get("grams", 0.0) or 0.0)
        qty_escalada = round(grams_base * factor, 2)
        pct = float(item.get("pct", 0.0) or 0.0)
        func = item.get("func", "")
        ing_name = item.get("name", "")

        mp = _buscar_mp_en_stock(ing_name, stock_rows)
        if mp is None:
            resultado.append({
                "type": "ingredient",
                "name": ing_name,
                "func": func,
                "pct": pct,
                "qty": qty_escalada,
                "unit": unit,
                "mp_erp": None,
                "stock_disp": None,
                "faltante": 0.0,
                "estado": "sin_vincular",
            })
            continue

        ub = mp["unidad_base"]
        conv = get_conversion_factor(ub, unit)
        if conv <= 0:
            # Fallback razonable entre g/kg/ml cuando las tablas comparten volumen/masa aprox.
            conv = 1000.0 if ub in ("kg", "lt") and unit in ("g", "ml") else 1.0
        stock_en_unidad = mp["stock_actual"] * conv

        faltante = max(0.0, qty_escalada - stock_en_unidad)
        if stock_en_unidad >= qty_escalada * 1.15:
            estado = "ok"
        elif stock_en_unidad >= qty_escalada - 1e-6:
            estado = "justo"
        else:
            estado = "faltante"

        resultado.append({
            "type": "ingredient",
            "name": ing_name,
            "func": func,
            "pct": pct,
            "qty": qty_escalada,
            "unit": unit,
            "mp_erp": mp["ingrediente"],
            "stock_disp": round(stock_en_unidad, 1),
            "faltante": round(faltante, 1),
            "estado": estado,
        })

    return resultado


def generar_hoja_cocina_pdf(recipe, target_g, filas_cruce, meta_erp=None):
    """Genera el PDF A4 imprimible de Hoja de Producción / Cocina para planta."""
    if FPDF is None:
        raise RuntimeError("La librería fpdf2 no está instalada en el entorno.")

    class HojaCocinaPDF(FPDF):
        def header(self):
            logo = _get_logo_path()
            if logo and self.page_no() == 1:
                try:
                    self.image(logo, x=10, y=8, w=20)
                except Exception:
                    pass
            x_title = 33 if (logo and self.page_no() == 1) else 10
            w_title = 190 - (x_title - 10)
            self.set_xy(x_title, 9)
            self.set_font("Helvetica", "B", 11)
            self.set_text_color(139, 30, 47)
            self.cell(w_title, 5, _clean_pdf_text("ROJO MALBEC  |  HOJA DE PRODUCCIÓN Y COCINA (POE)"), 0, 1, "L")
            self.set_x(x_title)
            self.set_font("Helvetica", "", 8.5)
            self.set_text_color(95, 95, 95)
            emitido = datetime.now().strftime("%d/%m/%Y %H:%M")
            self.cell(w_title, 4.5, _clean_pdf_text(f"Documento interno de elaboración - Emitido: {emitido}"), 0, 1, "L")
            self.set_draw_color(139, 30, 47)
            y_line = 29 if self.page_no() == 1 else 21
            self.line(10, y_line, 200, y_line)
            self.set_y(y_line + 3)

        def footer(self):
            self.set_y(-13)
            self.set_font("Helvetica", "I", 8)
            self.set_text_color(120, 120, 120)
            self.cell(140, 6, _clean_pdf_text("Rojo Malbec - Vademécum Privado de Planta"), 0, 0, "L")
            self.cell(50, 6, _clean_pdf_text(f"Página {self.page_no()}/{{nb}}"), 0, 0, "R")

    pdf = HojaCocinaPDF()
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.add_page()

    # Título y metadatos del lote
    cat_info = CATEGORY_META.get(recipe.get("category", "blends"), {"label": "Blends"})
    pdf.set_font("Helvetica", "B", 15)
    pdf.set_text_color(20, 20, 20)
    pdf.multi_cell(190, 7, _clean_pdf_text(recipe.get("name", "")))

    if recipe.get("tagline"):
        pdf.set_font("Helvetica", "I", 9.5)
        pdf.set_text_color(80, 80, 80)
        pdf.multi_cell(190, 5, _clean_pdf_text(recipe["tagline"]))
    pdf.ln(2)

    # Caja resumen del lote
    gramaje_env = (meta_erp or {}).get("gramaje_venta", 0.0) or 0.0
    codigo_erp = (meta_erp or {}).get("codigo", "") or recipe.get("id", "")[:14]
    env_texto = f"~{round(float(target_g) / gramaje_env)} envases x {gramaje_env:.0f} g" if gramaje_env > 0 else "Según fraccionamiento"
    lote_kg = float(target_g) / 1000.0

    pdf.set_fill_color(246, 243, 241)
    pdf.set_draw_color(210, 200, 196)
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", "B", 9.5)
    pdf.cell(63, 7, _clean_pdf_text(f" LOTE OBJETIVO: {float(target_g):,.0f} g ({lote_kg:.2f} kg)"), 1, 0, "L", True)
    pdf.cell(64, 7, _clean_pdf_text(f" ENVASADO EST.: {env_texto}"), 1, 0, "L", True)
    pdf.cell(63, 7, _clean_pdf_text(f" LÍNEA: {cat_info['label']}  |  Cód: {codigo_erp}"), 1, 1, "L", True)

    pdf.set_font("Helvetica", "", 8.5)
    pdf.cell(190, 6.5, _clean_pdf_text(" Lote N°: _____________________    Responsable Pesaje: _________________________    Fecha: ____/____/202__"), 1, 1, "L")
    pdf.ln(3)

    # Alerta de alérgenos si corresponde
    if recipe.get("allergens"):
        pdf.set_fill_color(255, 242, 232)
        pdf.set_draw_color(217, 119, 6)
        pdf.set_text_color(146, 64, 14)
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.multi_cell(190, 5, _clean_pdf_text(f"ALÉRGENOS / ADVERTENCIA: {recipe['allergens']}"), 1, "L", True)
        pdf.ln(3)

    # Tabla de fórmula escalada
    pdf.set_font("Helvetica", "B", 10.5)
    pdf.set_text_color(139, 30, 47)
    pdf.cell(190, 6.5, _clean_pdf_text("1. FÓRMULA DE PESAJE EN MESADA"), 0, 1, "L")

    pdf.set_fill_color(45, 45, 48)
    pdf.set_text_color(255, 255, 255)
    pdf.set_draw_color(180, 180, 180)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.cell(10, 6.5, "OK", 1, 0, "C", True)
    pdf.cell(88, 6.5, _clean_pdf_text(" Producto / Ingrediente"), 1, 0, "L", True)
    pdf.cell(26, 6.5, _clean_pdf_text("Cantidad "), 1, 0, "R", True)
    pdf.cell(15, 6.5, "%", 1, 0, "R", True)
    pdf.cell(51, 6.5, _clean_pdf_text(" Rol / Función"), 1, 1, "L", True)

    total_peso = 0.0
    for idx, row in enumerate(filas_cruce):
        if row.get("type") == "divider":
            pdf.set_fill_color(235, 224, 226)
            pdf.set_text_color(120, 20, 35)
            pdf.set_font("Helvetica", "B", 8.5)
            pdf.cell(190, 6, _clean_pdf_text(f"  {row.get('name', '').upper()}"), 1, 1, "L", True)
            continue

        peso = float(row.get("qty", 0.0) or 0.0)
        unit = row.get("unit", "g")
        total_peso += peso
        zebra = idx % 2 == 1
        pdf.set_fill_color(249, 249, 250) if zebra else pdf.set_fill_color(255, 255, 255)
        pdf.set_text_color(20, 20, 20)

        pdf.set_font("Helvetica", "", 8.5)
        pdf.cell(10, 6, "[  ]", 1, 0, "C", zebra)
        ing_txt = _clean_pdf_text(row.get("name", ""))[:50]
        func_txt = _clean_pdf_text(row.get("func", "") or "-")[:30]
        pdf.cell(88, 6, f" {ing_txt}", 1, 0, "L", zebra)
        pdf.set_font("Helvetica", "B", 9)
        peso_str = f"{peso:,.1f} {unit} " if peso < 10 else f"{peso:,.0f} {unit} " if abs(peso - round(peso)) < 0.05 else f"{peso:,.1f} {unit} "
        pdf.cell(26, 6, _clean_pdf_text(peso_str), 1, 0, "R", zebra)
        pdf.set_font("Helvetica", "", 8.5)
        pdf.cell(15, 6, f"{row.get('pct', 0.0):.1f}% ", 1, 0, "R", zebra)
        pdf.set_text_color(90, 90, 90)
        pdf.cell(51, 6, f" {func_txt}", 1, 1, "L", zebra)
        pdf.set_text_color(20, 20, 20)

    pdf.set_fill_color(238, 238, 240)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(98, 6.5, _clean_pdf_text("TOTAL FÓRMULA VERIFICADA EN BALANZA "), 1, 0, "R", True)
    pdf.cell(26, 6.5, _clean_pdf_text(f"{total_peso:,.1f} g "), 1, 0, "R", True)
    pdf.cell(66, 6.5, _clean_pdf_text(" 100.0%"), 1, 1, "L", True)
    pdf.ln(4)

    # 2. Secciones técnicas y POE
    for sec in recipe.get("sections", []):
        title = sec.get("title", "")
        content_list = sec.get("content", [])
        if not content_list:
            continue

        if pdf.get_y() > 250:
            pdf.add_page()
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(139, 30, 47)
        pdf.cell(190, 6, _clean_pdf_text(title.upper()), 0, 1, "L")
        pdf.set_draw_color(220, 220, 220)
        pdf.line(10, pdf.get_y(), 200, pdf.get_y())
        pdf.ln(1.5)

        for item in content_list:
            if item.get("type") == "p":
                txt = _clean_pdf_text(item.get("text", ""))
                if not txt:
                    continue
                is_step = bool(re.match(r"^(PASO|ETAPA|FASE|\d+[.)]|[-•])", txt.upper()))
                pdf.set_font("Helvetica", "B" if is_step else "", 8.5)
                pdf.set_text_color(30, 30, 30)
                pref = "[  ] " if re.match(r"^(PASO|\d+[.)])", txt.upper()) else ""
                pdf.multi_cell(190, 4.5, pref + txt)
                pdf.ln(0.8)
            elif item.get("type") == "table":
                tbl = item.get("data") or []
                if not tbl:
                    continue
                num_cols = max(len(r) for r in tbl)
                if num_cols <= 0:
                    continue
                col_w = 190.0 / num_cols
                for r_idx, row in enumerate(tbl):
                    if pdf.get_y() > 268:
                        pdf.add_page()
                    if r_idx == 0:
                        pdf.set_fill_color(240, 240, 242)
                        pdf.set_font("Helvetica", "B", 8)
                    else:
                        pdf.set_fill_color(255, 255, 255)
                        pdf.set_font("Helvetica", "", 8)
                    pdf.set_text_color(25, 25, 25)
                    row_padded = list(row) + [""] * (num_cols - len(row))
                    max_chars = max(10, int(col_w * 0.48))
                    lineas_txt = [_clean_pdf_text(c)[:max_chars] for c in row_padded[:num_cols]]
                    for c_txt in lineas_txt:
                        pdf.cell(col_w, 5, f" {c_txt}", 1, 0, "L", r_idx == 0)
                    pdf.ln(5)
                pdf.ln(2)
        pdf.ln(2)

    return bytes(pdf.output())


def renderizar_ficha_vademecum_html(recipe, target_g, filas_cruce, meta_erp=None):
    """Genera la vista HTML interactiva estilo Rojo Malbec Lab para incrustar en el ERP."""
    meta = meta_erp or {}
    cat_info = CATEGORY_META.get(recipe.get("category", "blends"), {"label": "Blends", "emoji": "🌿"})
    rec_id = html.escape(str(recipe.get("id", "receta")))
    rec_name = html.escape(str(recipe.get("name", "")))
    tagline = html.escape(str(recipe.get("tagline", "") or ""))
    botanicals = html.escape(str(recipe.get("botanicals", "") or ""))
    allergens = html.escape(str(recipe.get("allergens", "") or ""))
    mod_date = html.escape(str(recipe.get("mod_date", "") or ""))

    estado_key = meta.get("estado_key", recipe.get("erp_status", "activa"))
    estado_lbl = html.escape(str(meta.get("estado_label", "Activa ERP")))
    cod_erp = html.escape(str(meta.get("codigo", "") or ""))
    gramaje_v = float(meta.get("gramaje_venta", 0.0) or 0.0)
    target_val = float(target_g or 1000.0)
    lote_kg = target_val / 1000.0
    env_est = f" · ~{round(target_val / gramaje_v)} envases x {gramaje_v:.0f} g" if gramaje_v > 0 else ""

    if estado_key == "activa":
        badge_cls, badge_ico = "badge-ok", "✓"
    elif estado_key == "solo_ficha":
        badge_cls, badge_ico = "badge-warn", "★"
    else:
        badge_cls, badge_ico = "badge-err", "✕"

    ings_solo = [r for r in filas_cruce if r.get("type") == "ingredient"]
    faltantes = [r for r in ings_solo if r.get("estado") == "faltante"]
    justos = [r for r in ings_solo if r.get("estado") == "justo"]

    stock_banner_html = ""
    if faltantes:
        nombres_falt = html.escape(", ".join(f"{r['name']} (-{r['faltante']:,.0f} {r.get('unit','g')})" for r in faltantes))
        stock_banner_html = f'<div class="banner banner-err"><strong>✕ Faltante en Stock MP ({len(faltantes)}):</strong> {nombres_falt}</div>'
    elif justos:
        nombres_just = html.escape(", ".join(r["name"] for r in justos))
        stock_banner_html = f'<div class="banner banner-warn"><strong>⚠ Stock justo en MP:</strong> {nombres_just}</div>'
    elif any(r.get("estado") == "ok" for r in ings_solo):
        stock_banner_html = '<div class="banner banner-info"><strong>📦 Stock MP:</strong> Disponible en RojoMalbec DB para los ingredientes vinculados.</div>'

    allergens_html = (
        f'<div class="banner banner-warn"><strong>⚠ Alérgenos / Declaración:</strong> {allergens}</div>'
        if allergens else ""
    )

    # Construcción de filas de fórmula: ✓ | Producto | Cantidad | % | Stock MP | (Función al final, oculta por defecto)
    rows_html_parts = []
    total_peso = 0.0
    for idx, r in enumerate(filas_cruce):
        if r.get("type") == "divider":
            div_name = html.escape(str(r.get("name", "")).upper())
            rows_html_parts.append(
                f'<tr class="div-row"><td colspan="6">{div_name}</td></tr>'
            )
            continue

        peso = float(r.get("qty", 0.0) or 0.0)
        total_peso += peso
        unit = html.escape(str(r.get("unit", "g")))
        pct = float(r.get("pct", 0.0) or 0.0)
        nom_ing = html.escape(str(r.get("name", "")))
        func_txt = html.escape(str(r.get("func") or "—"))
        mp_erp = html.escape(str(r.get("mp_erp") or ""))

        if peso < 10:
            peso_str = f"{peso:,.1f} {unit}"
        elif abs(peso - round(peso)) < 0.05:
            peso_str = f"{peso:,.0f} {unit}"
        else:
            peso_str = f"{peso:,.1f} {unit}"

        est = r.get("estado", "sin_vincular")
        if est == "ok":
            st_html = f'<span class="st st-ok" title="MP: {mp_erp}">Hay {r["stock_disp"]:,.0f} {unit}</span>'
        elif est == "justo":
            st_html = f'<span class="st st-warn" title="MP: {mp_erp}">Justo ({r["stock_disp"]:,.0f} {unit})</span>'
        elif est == "faltante":
            st_html = f'<span class="st st-err" title="MP: {mp_erp}">Falta {r["faltante"]:,.0f} {unit}</span>'
        else:
            st_html = '<span class="st st-mute">—</span>'

        chk_key = f"erp_vad_{rec_id}_{idx}"
        rows_html_parts.append(
            f'<tr class="ing-row" data-key="{chk_key}" onclick="toggleRow(this, event)">'
            f'<td class="c-chk"><input type="checkbox" id="{chk_key}"></td>'
            f'<td class="c-name">{nom_ing}</td>'
            f'<td class="c-qty">{peso_str}</td>'
            f'<td class="c-pct">{pct:.2f}%</td>'
            f'<td class="c-st">{st_html}</td>'
            f'<td class="c-func col-func">{func_txt}</td>'
            f'</tr>'
        )

    rows_html = "\n".join(rows_html_parts)
    total_str = f"{total_peso:,.0f} g" if abs(total_peso - round(total_peso)) < 0.05 else f"{total_peso:,.1f} g"

    # Secciones POE y Notas Técnicas
    sec_parts = []
    for s_idx, sec in enumerate(recipe.get("sections", [])):
        sec_title = html.escape(str(sec.get("title", f"Sección {s_idx + 1}")))
        is_proc = any(k in sec_title.upper() for k in ["MÉTODO", "METODO", "ELABORACIÓN", "ELABORACION", "PROCESO", "PROCEDIMIENTO", "PASO"])
        open_attr = " open" if is_proc else ""
        body_parts = []
        for c_idx, item in enumerate(sec.get("content", [])):
            if item.get("type") == "p":
                txt_raw = str(item.get("text", ""))
                txt_esc = html.escape(txt_raw)
                if re.match(r"^(PASO|\d+[.)])", txt_raw.strip().upper()):
                    sk = f"erp_vad_step_{rec_id}_{s_idx}_{c_idx}"
                    body_parts.append(
                        f'<label class="step-row" data-key="{sk}">'
                        f'<input type="checkbox" onchange="toggleStep(this, \'{sk}\')">'
                        f'<span>{txt_esc}</span></label>'
                    )
                else:
                    body_parts.append(f'<p class="sec-p">{txt_esc}</p>')
            elif item.get("type") == "table":
                tbl = item.get("data") or []
                if tbl:
                    t_rows = []
                    for r_i, tr in enumerate(tbl):
                        tag = "th" if r_i == 0 else "td"
                        cells = "".join(f"<{tag}>{html.escape(str(td))}</{tag}>" for td in tr)
                        t_rows.append(f"<tr>{cells}</tr>")
                    body_parts.append(f'<table class="sec-tbl">{"".join(t_rows)}</table>')

        if body_parts:
            sec_parts.append(
                f'<details class="poe-box"{open_attr}>'
                f'<summary>{sec_title}</summary>'
                f'<div class="poe-body">{"".join(body_parts)}</div>'
                f'</details>'
            )

    secs_html = (
        '<div class="poe-wrap"><div class="poe-heading">📋 PROCEDIMIENTO OPERATIVO (POE) Y ESPECIFICACIONES</div>'
        + "".join(sec_parts) + "</div>"
        if sec_parts else ""
    )

    tagline_html = f'<div class="tagline">{tagline}</div>' if tagline else ""
    botan_html = f'<div class="botan">🌿 {botanicals}</div>' if botanicals else ""
    cod_pill = f'<span class="pill pill-code">Cód: {cod_erp}</span>' if cod_erp else ""
    mod_pill = f'<span class="pill pill-mute">Act: {mod_date}</span>' if mod_date else ""

    html_doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<style>
  :root {{
    --bg: #141416;
    --card: #1c1c1e;
    --card2: #222226;
    --border: #2e2e34;
    --red: #9e1b32;
    --red-soft: rgba(158, 27, 50, 0.20);
    --gold: #d4af37;
    --txt: #f3f3f5;
    --muted: #a1a1aa;
    --ok-bg: rgba(34, 197, 94, 0.14);
    --ok-txt: #4ade80;
    --chk-row: #0d281a;
    --chk-txt: #6ee7b7;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }}
  body {{ background: transparent; color: var(--txt); padding: 2px 0 8px 0; }}
  .lab-shell {{
    background: var(--bg);
    border: 1px solid var(--border);
    border-radius: 14px;
    padding: 18px 20px;
    max-width: 960px;
    margin: 0 auto;
  }}
  .top-hdr {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: flex-start;
    gap: 12px;
    padding-bottom: 14px;
    border-bottom: 1px solid var(--border);
  }}
  .cat-kicker {{ font-size: 0.78rem; letter-spacing: 0.06em; text-transform: uppercase; color: var(--gold); font-weight: 700; margin-bottom: 4px; }}
  .top-hdr h2 {{ font-size: 1.42rem; font-weight: 700; color: #ffffff; line-height: 1.25; }}
  .tagline {{ color: #d4d4d8; font-size: 0.9rem; margin-top: 4px; }}
  .botan {{ color: var(--muted); font-size: 0.82rem; margin-top: 4px; }}
  .pills {{ display: flex; flex-wrap: wrap; gap: 6px; align-items: center; justify-content: flex-end; }}
  .pill {{ font-size: 0.78rem; padding: 4px 10px; border-radius: 999px; font-weight: 600; border: 1px solid var(--border); background: var(--card); }}
  .pill-lote {{ background: var(--red-soft); border-color: rgba(158,27,50,0.55); color: #fda4af; }}
  .pill-code {{ color: var(--gold); border-color: rgba(212,175,55,0.35); }}
  .pill-mute {{ color: var(--muted); font-weight: 500; }}
  .badge-ok {{ background: var(--ok-bg); color: var(--ok-txt); border-color: rgba(34,197,94,0.35); }}
  .badge-warn {{ background: rgba(245,158,11,0.16); color: #fbbf24; border-color: rgba(245,158,11,0.4); }}
  .badge-err {{ background: rgba(239,68,68,0.16); color: #f87171; border-color: rgba(239,68,68,0.4); }}

  .banner {{ padding: 9px 13px; border-radius: 9px; font-size: 0.86rem; margin-top: 12px; line-height: 1.4; }}
  .banner-err {{ background: rgba(185,28,28,0.22); border: 1px solid rgba(239,68,68,0.45); color: #fecaca; }}
  .banner-warn {{ background: rgba(180,83,9,0.20); border: 1px solid rgba(245,158,11,0.45); color: #fde68a; }}
  .banner-info {{ background: rgba(148,163,184,0.12); border: 1px solid rgba(148,163,184,0.28); color: #e2e8f0; }}

  .tbl-bar {{
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
    margin: 16px 0 10px 0;
  }}
  .tbl-title {{ font-size: 0.84rem; font-weight: 700; letter-spacing: 0.06em; color: var(--gold); }}
  .tbl-actions {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .btn-mini {{
    background: var(--card2);
    color: var(--txt);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 5px 11px;
    font-size: 0.8rem;
    font-weight: 600;
    cursor: pointer;
    transition: all 0.15s ease;
  }}
  .btn-mini:hover {{ border-color: var(--gold); color: #fff; }}
  .btn-mini.active {{ background: var(--red-soft); border-color: var(--red); color: #fecdd3; }}

  .tbl-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: 10px; background: var(--card); }}
  table.formula {{ width: 100%; border-collapse: collapse; }}
  table.formula thead th {{
    background: #18181b;
    color: #d4af37;
    font-size: 0.74rem;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    padding: 11px 10px;
    border-bottom: 1px solid var(--border);
    text-align: left;
    white-space: nowrap;
  }}
  table.formula thead th.r {{ text-align: right; }}
  table.formula thead th.c {{ text-align: center; width: 42px; }}
  table.formula tbody tr.ing-row {{ border-bottom: 1px solid #26262b; cursor: pointer; transition: background 0.12s ease; }}
  table.formula tbody tr.ing-row:hover {{ background: #242429; }}
  table.formula tbody td {{ padding: 11px 10px; vertical-align: middle; font-size: 0.94rem; }}
  td.c-chk {{ text-align: center; width: 42px; }}
  td.c-chk input {{ width: 18px; height: 18px; accent-color: #22c55e; cursor: pointer; vertical-align: middle; }}
  td.c-name {{ font-weight: 600; color: #f4f4f5; min-width: 190px; }}
  td.c-qty {{ text-align: right; font-weight: 700; font-size: 1.03rem; color: #ffffff; white-space: nowrap; }}
  td.c-st {{ text-align: right; white-space: nowrap; }}
  td.c-pct {{ text-align: right; color: var(--muted); font-size: 0.86rem; white-space: nowrap; }}
  td.c-func {{ color: #b4b4bd; font-size: 0.83rem; line-height: 1.35; min-width: 190px; }}

  .col-func {{ display: none; }}
  table.formula.show-func .col-func {{ display: table-cell; }}

  tr.ing-row.checked {{ background: var(--chk-row) !important; }}
  tr.ing-row.checked td.c-name,
  tr.ing-row.checked td.c-qty,
  tr.ing-row.checked td.c-pct {{ color: var(--chk-txt) !important; text-decoration: line-through; opacity: 0.82; }}
  tr.ing-row.checked td.c-func {{ opacity: 0.6; }}

  tr.div-row td {{
    background: #23161b;
    color: #f3c6ce;
    border-left: 3px solid var(--red);
    border-bottom: 1px solid #352027;
    padding: 8px 12px;
    font-size: 0.79rem;
    font-weight: 700;
    letter-spacing: 0.05em;
  }}

  tfoot td {{
    background: #18181b;
    border-top: 2px solid var(--border);
    padding: 10px 10px;
    font-weight: 700;
    color: var(--gold);
    font-size: 0.92rem;
  }}
  tfoot td.r {{ text-align: right; }}

  .st {{ display: inline-block; padding: 3px 8px; border-radius: 6px; font-size: 0.78rem; font-weight: 600; }}
  .st-ok {{ background: rgba(148,163,184,0.12); color: #cbd5e1; }}
  .st-warn {{ background: rgba(245,158,11,0.16); color: #fbbf24; }}
  .st-err {{ background: rgba(239,68,68,0.18); color: #fca5a5; }}
  .st-mute {{ color: #71717a; }}

  .poe-wrap {{ margin-top: 18px; }}
  .poe-heading {{ font-size: 0.84rem; font-weight: 700; letter-spacing: 0.06em; color: var(--gold); margin-bottom: 8px; }}
  details.poe-box {{
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    margin-bottom: 8px;
    overflow: hidden;
  }}
  details.poe-box summary {{
    padding: 10px 14px;
    font-weight: 600;
    font-size: 0.92rem;
    color: #f4f4f5;
    cursor: pointer;
    list-style: none;
    background: #202024;
  }}
  details.poe-box[open] summary {{ border-bottom: 1px solid var(--border); color: var(--gold); }}
  .poe-body {{ padding: 12px 14px; }}
  .sec-p {{ color: #d4d4d8; font-size: 0.88rem; line-height: 1.5; margin-bottom: 7px; }}
  .step-row {{
    display: flex;
    align-items: flex-start;
    gap: 10px;
    padding: 7px 9px;
    border-radius: 8px;
    margin-bottom: 5px;
    background: #18181b;
    cursor: pointer;
    font-size: 0.88rem;
    line-height: 1.45;
  }}
  .step-row input {{ margin-top: 3px; width: 16px; height: 16px; accent-color: #22c55e; flex-shrink: 0; }}
  .step-row.step-done {{ background: var(--chk-row); color: var(--chk-txt); text-decoration: line-through; opacity: 0.85; }}

  table.sec-tbl {{ width: 100%; border-collapse: collapse; margin: 8px 0; font-size: 0.84rem; }}
  table.sec-tbl th, table.sec-tbl td {{ border: 1px solid var(--border); padding: 6px 8px; text-align: left; }}
  table.sec-tbl th {{ background: #26262b; color: var(--gold); }}
</style>
</head>
<body>
<div class="lab-shell" id="labRoot">
  <div class="top-hdr">
    <div>
      <div class="cat-kicker">{cat_info['emoji']} {html.escape(cat_info['label'])}</div>
      <h2>{rec_name}</h2>
      {tagline_html}
      {botan_html}
    </div>
    <div class="pills">
      <span class="pill pill-lote">Lote: {target_val:,.0f} g ({lote_kg:.2f} kg){env_est}</span>
      <span class="pill {badge_cls}">{badge_ico} {estado_lbl}</span>
      {cod_pill}
      {mod_pill}
    </div>
  </div>

  {allergens_html}
  {stock_banner_html}

  <div class="tbl-bar">
    <div class="tbl-title">⚖️ FÓRMULA DE PESAJE EN MESADA</div>
    <div class="tbl-actions">
      <button type="button" class="btn-mini" id="btnFunc" onclick="toggleFunc()">👁️ Mostrar función técnica</button>
      <button type="button" class="btn-mini" onclick="clearAllChecks()">🧹 Limpiar tildes</button>
    </div>
  </div>

  <div class="tbl-wrap">
    <table class="formula" id="formulaTbl">
      <thead>
        <tr>
          <th class="c">✓</th>
          <th>Producto / Ingrediente</th>
          <th class="r">Cantidad</th>
          <th class="r">%</th>
          <th class="r">Stock MP</th>
          <th class="col-func">Función Técnica</th>
        </tr>
      </thead>
      <tbody>
        {rows_html}
      </tbody>
      <tfoot>
        <tr>
          <td></td>
          <td>TOTAL FÓRMULA VERIFICADA EN BALANZA</td>
          <td class="r">{total_str}</td>
          <td class="r">100.0%</td>
          <td class="r"></td>
          <td class="col-func"></td>
        </tr>
      </tfoot>
    </table>
  </div>

  {secs_html}
</div>

<script>
  const REC_ID = {json.dumps(rec_id)};
  function syncHeight() {{
    try {{
      if (window.frameElement) {{
        const h = document.getElementById('labRoot').scrollHeight + 18;
        window.frameElement.style.height = h + 'px';
      }}
    }} catch (e) {{}}
  }}

  function toggleRow(tr, evt) {{
    const key = tr.getAttribute('data-key');
    const cb = tr.querySelector('input[type="checkbox"]');
    if (!cb) return;
    if (evt && evt.target !== cb) {{
      cb.checked = !cb.checked;
    }}
    tr.classList.toggle('checked', cb.checked);
    try {{
      if (cb.checked) localStorage.setItem(key, '1');
      else localStorage.removeItem(key);
    }} catch (e) {{}}
  }}

  function toggleStep(cb, key) {{
    const lbl = cb.closest('.step-row');
    if (lbl) lbl.classList.toggle('step-done', cb.checked);
    try {{
      if (cb.checked) localStorage.setItem(key, '1');
      else localStorage.removeItem(key);
    }} catch (e) {{}}
  }}

  function toggleFunc() {{
    const tbl = document.getElementById('formulaTbl');
    const btn = document.getElementById('btnFunc');
    const show = tbl.classList.toggle('show-func');
    btn.classList.toggle('active', show);
    btn.textContent = show ? '🙈 Ocultar función técnica' : '👁️ Mostrar función técnica';
    try {{ localStorage.setItem('erp_vad_show_func', show ? '1' : '0'); }} catch (e) {{}}
    syncHeight();
  }}

  function clearAllChecks() {{
    document.querySelectorAll('tr.ing-row').forEach(tr => {{
      const k = tr.getAttribute('data-key');
      const cb = tr.querySelector('input[type="checkbox"]');
      if (cb) cb.checked = false;
      tr.classList.remove('checked');
      try {{ localStorage.removeItem(k); }} catch (e) {{}}
    }});
    document.querySelectorAll('.step-row').forEach(lbl => {{
      const k = lbl.getAttribute('data-key');
      const cb = lbl.querySelector('input[type="checkbox"]');
      if (cb) cb.checked = false;
      lbl.classList.remove('step-done');
      try {{ localStorage.removeItem(k); }} catch (e) {{}}
    }});
  }}

  (function initState() {{
    try {{
      if (localStorage.getItem('erp_vad_show_func') === '1') {{
        toggleFunc();
      }}
      document.querySelectorAll('tr.ing-row').forEach(tr => {{
        const k = tr.getAttribute('data-key');
        if (localStorage.getItem(k) === '1') {{
          const cb = tr.querySelector('input[type="checkbox"]');
          if (cb) cb.checked = true;
          tr.classList.add('checked');
        }}
      }});
      document.querySelectorAll('.step-row').forEach(lbl => {{
        const k = lbl.getAttribute('data-key');
        if (localStorage.getItem(k) === '1') {{
          const cb = lbl.querySelector('input[type="checkbox"]');
          if (cb) cb.checked = true;
          lbl.classList.add('step-done');
        }}
      }});
    }} catch (e) {{}}
    syncHeight();
    if (typeof ResizeObserver !== 'undefined') {{
      new ResizeObserver(syncHeight).observe(document.getElementById('labRoot'));
    }}
  }})();
</script>
</body>
</html>"""

    # Alto inicial estimado por si el iframe no permite resize directo
    div_count = sum(1 for r in filas_cruce if r.get("type") == "divider")
    ing_count = len(ings_solo)
    est_height = min(1300, max(540, 265 + ing_count * 44 + div_count * 34 + len(sec_parts) * 75))
    return html_doc, est_height


def generar_vademecum_html(recipes):
    """Genera una versión HTML autocontenida del Vademécum para descargar y usar sin conexión en planta/celular."""
    data_json = json.dumps(recipes, ensure_ascii=False)
    fecha_gen = datetime.now().strftime("%d/%m/%Y %H:%M")

    # HTML autocontenido liviano con el mismo escalador, filtros, búsqueda y checklist persistente
    return f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Vademécum Rojo Malbec — Offline ({fecha_gen})</title>
<style>
  :root {{ --bg:#141416; --card:#1c1c1e; --border:#2c2c30; --red:#9e1b32; --gold:#d4af37; --txt:#f3f3f4; --muted:#a1a1aa; }}
  * {{ box-sizing:border-box; margin:0; padding:0; font-family:Inter,system-ui,-apple-system,sans-serif; }}
  body {{ background:var(--bg); color:var(--txt); padding:16px; max-width:1100px; margin:auto; }}
  header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:10px; border-bottom:1px solid var(--border); padding-bottom:12px; margin-bottom:14px; }}
  h1 {{ font-size:1.3rem; color:var(--gold); }}
  .controls {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:14px; }}
  input, select, button {{ background:var(--card); color:var(--txt); border:1px solid var(--border); padding:8px 12px; border-radius:8px; font-size:0.9rem; }}
  button {{ cursor:pointer; }}
  button.active {{ background:var(--red); border-color:var(--red); font-weight:600; }}
  .grid {{ display:grid; grid-template-columns:280px 1fr; gap:16px; }}
  @media (max-width:780px) {{ .grid {{ grid-template-columns:1fr; }} }}
  .list {{ background:var(--card); border:1px solid var(--border); border-radius:10px; max-height:76vh; overflow:auto; padding:8px; }}
  .item {{ padding:9px 10px; border-radius:7px; cursor:pointer; margin-bottom:4px; border-left:3px solid transparent; }}
  .item:hover {{ background:#26262a; }}
  .item.sel {{ background:#2a171c; border-left-color:var(--red); }}
  .item small {{ color:var(--muted); display:block; font-size:0.75rem; }}
  .badge {{ display:inline-block; font-size:0.7rem; padding:2px 6px; border-radius:4px; margin-top:3px; }}
  .b-solo {{ background:rgba(245,158,11,.15); color:#fbbf24; }}
  .b-arch {{ background:rgba(239,68,68,.15); color:#f87171; }}
  .detail {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:18px; }}
  .scales {{ display:flex; flex-wrap:wrap; gap:6px; margin:12px 0; align-items:center; }}
  table {{ width:100%; border-collapse:collapse; margin-top:8px; }}
  th, td {{ border-bottom:1px solid var(--border); padding:8px 6px; text-align:left; font-size:0.9rem; }}
  th {{ color:var(--muted); font-size:0.78rem; text-transform:uppercase; }}
  tr.done {{ background:#0d281a; }}
  tr.done td {{ color:#6ee7b7 !important; text-decoration:line-through; opacity:.82; }}
  .col-func {{ display:none; }}
  table.show-func .col-func {{ display:table-cell; }}
  .div-row td {{ background:#241b1e; color:#f3b5bf; font-weight:600; font-size:0.82rem; border-left:3px solid var(--red); }}
  .sec {{ margin-top:16px; padding-top:12px; border-top:1px solid var(--border); }}
  .sec h3 {{ color:var(--gold); font-size:0.98rem; margin-bottom:6px; }}
  .sec p {{ font-size:0.88rem; line-height:1.45; margin-bottom:6px; color:#ddd; }}
  .alert {{ background:rgba(245,158,11,.12); border:1px solid rgba(245,158,11,.4); color:#fcd34d; padding:8px 12px; border-radius:8px; margin:10px 0; font-size:0.85rem; }}
  @media print {{ body {{ background:#fff; color:#000; }} .controls, .list {{ display:none; }} .grid {{ display:block; }} .detail {{ border:none; padding:0; }} }}
</style>
</head>
<body>
<header>
  <div><h1>Vademécum Privado — Rojo Malbec</h1><small style="color:var(--muted)">Exportado desde ERP ({fecha_gen})</small></div>
  <button onclick="window.print()">Imprimir Ficha</button>
</header>
<div class="controls">
  <input id="q" type="search" placeholder="Buscar receta o ingrediente..." oninput="renderList()" style="flex:1;min-width:200px">
  <button class="cat active" data-cat="all" onclick="setCat('all',this)">Todos</button>
  <button class="cat" data-cat="sales" onclick="setCat('sales',this)">Sales</button>
  <button class="cat" data-cat="blends" onclick="setCat('blends',this)">Blends</button>
  <button class="cat" data-cat="pimientas" onclick="setCat('pimientas',this)">Pimientas</button>
  <button class="cat" data-cat="tes" onclick="setCat('tes',this)">Tés</button>
  <button class="cat" data-cat="solo_ficha" onclick="setCat('solo_ficha',this)">Solo Ficha</button>
</div>
<div class="grid">
  <div class="list" id="list"></div>
  <div class="detail" id="detail">Elegí una ficha de la lista.</div>
</div>
<script>
const RECIPES = {data_json};
let curCat = 'all', curId = RECIPES[0]?.id || '', targetG = 1000;
function esc(s) {{ return String(s||'').replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}})[m]); }}
function setCat(c, btn) {{ curCat = c; document.querySelectorAll('.cat').forEach(b=>b.classList.remove('active')); btn.classList.add('active'); renderList(); }}
function renderList() {{
  const q = document.getElementById('q').value.trim().toLowerCase();
  const list = document.getElementById('list');
  const filtered = RECIPES.filter(r => {{
    if (curCat === 'solo_ficha' && r.erp_status !== 'solo_ficha') return false;
    if (curCat !== 'all' && curCat !== 'solo_ficha' && r.category !== curCat) return false;
    if (!q) return true;
    const ing = (r.formula||[]).map(x=>x.name||'').join(' ').toLowerCase();
    return r.name.toLowerCase().includes(q) || ing.includes(q);
  }});
  list.innerHTML = filtered.map(r => {{
    const badge = r.erp_status==='solo_ficha' ? '<span class="badge b-solo">Solo Ficha</span>' : (r.erp_status==='archivada' ? '<span class="badge b-arch">Archivada</span>' : '');
    return `<div class="item ${{r.id===curId?'sel':''}}" onclick="sel('${{esc(r.id)}}')"><strong>${{esc(r.name)}}</strong><small>${{esc(r.category.toUpperCase())}}</small>${{badge}}</div>`;
  }}).join('') || '<p style="padding:10px;color:#888">Sin resultados</p>';
}}
function sel(id) {{ curId = id; targetG = 1000; renderList(); renderDetail(); }}
function setScale(g) {{ targetG = Math.max(10, Number(g)||1000); renderDetail(); }}
function tog(k, tr) {{ const v = !localStorage.getItem(k); if(v) localStorage.setItem(k,'1'); else localStorage.removeItem(k); tr.classList.toggle('done', v); }}
function togFunc() {{
  const t = document.getElementById('tblFormula');
  if (!t) return;
  const s = t.classList.toggle('show-func');
  localStorage.setItem('off_vad_func', s ? '1' : '0');
}}
function renderDetail() {{
  const r = RECIPES.find(x=>x.id===curId);
  if (!r) return;
  const base = Number(r.batch_size)||1000, f = targetG/base;
  const showFunc = localStorage.getItem('off_vad_func') === '1';
  const rows = (r.formula||[]).map((it, i) => {{
    if (it.type==='divider') return `<tr class="div-row"><td colspan="5">${{esc(it.name)}}</td></tr>`;
    const k = `chk_${{r.id}}_${{i}}`; const done = !!localStorage.getItem(k);
    const qty = (it.grams||0)*f;
    return `<tr class="${{done?'done':''}}" onclick="tog('${{k}}', this)"><td style="width:36px;text-align:center"><input type="checkbox" style="accent-color:#22c55e" ${{done?'checked':''}}></td><td><strong>${{esc(it.name)}}</strong></td><td style="text-align:right;white-space:nowrap"><strong>${{qty.toFixed(qty<10?1:0)}} ${{esc(it.unit||'g')}}</strong></td><td style="text-align:right;color:var(--muted)">${{(it.pct||0).toFixed(1)}}%</td><td class="col-func" style="color:var(--muted)">${{esc(it.func||'-')}}</td></tr>`;
  }}).join('');
  const secs = (r.sections||[]).map(s => {{
    const body = (s.content||[]).map(c => c.type==='p' ? `<p>${{esc(c.text)}}</p>` : `<table>${{(c.data||[]).map(row=>`<tr>${{row.map(td=>`<td>${{esc(td)}}</td>`).join('')}}</tr>`).join('')}}</table>`).join('');
    return `<div class="sec"><h3>${{esc(s.title)}}</h3>${{body}}</div>`;
  }}).join('');
  document.getElementById('detail').innerHTML = `
    <h2>${{esc(r.name)}}</h2>
    <p style="color:var(--muted);margin-top:4px">${{esc(r.tagline)}}</p>
    ${{r.allergens ? `<div class="alert">⚠ ${{esc(r.allergens)}}</div>` : ''}}
    <div class="scales">
      <span>Lote:</span>
      ${{[100,250,500,1000,2000,5000].map(g=>`<button class="${{targetG===g?'active':''}}" onclick="setScale(${{g}})">${{g>=1000?(g/1000)+' kg':g+' g'}}</button>`).join('')}}
      <input type="number" value="${{targetG}}" min="50" step="50" style="width:100px" onchange="setScale(this.value)"> g
      <button onclick="togFunc()" style="margin-left:auto">👁️ Función</button>
    </div>
    <table id="tblFormula" class="${{showFunc?'show-func':''}}"><thead><tr><th style="text-align:center">✓</th><th>Producto / Ingrediente</th><th style="text-align:right">Cantidad</th><th style="text-align:right">%</th><th class="col-func">Función</th></tr></thead><tbody>${{rows}}</tbody></table>
    ${{secs}}`;
}}
renderList(); renderDetail();
</script>
</body>
</html>"""
