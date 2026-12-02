# -*- coding: utf-8 -*-
"""
Módulo generador de Planilla de Control Visual de Stock Envasado.
Soporta exportación a:
1. App Táctil Offline para Celular (.html) con autoguardado y reporte WhatsApp/CSV.
2. Planilla Excel (.xlsx) con semáforo, filtros por familia y fórmulas automáticas.
3. Planilla A4 para Imprimir (.pdf) con casilleros de conteo manual.
"""
import io
import json
import unicodedata
from datetime import datetime
import pandas as pd

try:
    from fpdf import FPDF
except ImportError:
    FPDF = None

try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.formatting.rule import CellIsRule
except ImportError:
    openpyxl = None


def _norm_txt(s):
    if s is None:
        return ""
    t = unicodedata.normalize("NFKD", str(s).strip().lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def clasificar_familia_producto(nombre_producto):
    """Clasifica el producto en orden: 1° Sales, 2° Blends, 3° Pimientas, 4° Tés."""
    n = _norm_txt(nombre_producto)
    if n.startswith("sal ") or " sal " in f" {n} ":
        return 1, "Sales", "🧂 Sales"
    if "pimienta" in n:
        return 3, "Pimientas", "🌶️ Pimientas"
    if n.startswith("te ") or " te " in f" {n} " or "rooibos" in n or "karak" in n or "puerh" in n or "pu erh" in n or "pu-erh" in n or "zoco" in n:
        return 4, "Tés", "🍵 Tés"
    return 2, "Blends", "🌿 Blends"


def _to_float(val, default=0.0):
    if val is None or pd.isna(val):
        return default
    try:
        return float(str(val).replace(",", ".").strip())
    except Exception:
        return default


def clean_pdf_text(text):
    """Sanitiza caracteres fuera de latin-1 para FPDF."""
    if text is None:
        return ""
    s = str(text)
    replacements = {
        "ō": "o", "Ō": "O", "ū": "u", "Ū": "U",
        "ā": "a", "Ā": "A", "ē": "e", "Ē": "E",
        "ī": "i", "Ī": "I", "—": "-", "–": "-", "―": "-",
        "•": "*", "▸": ">", "►": ">", "…": "...",
        "’": "'", "‘": "'", "`": "'", "“": '"', "”": '"', "«": '"', "»": '"',
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    return s.encode("latin-1", "replace").decode("latin-1")


def construir_tabla_control_stock(df_r, df_lp, df_v):
    """
    Construye una tabla limpia con todos los productos activos ordenados por familia
    y su stock real calculado por Id_Receta (lotes producidos menos ventas), unificado con el ERP.
    """
    from modules.data_manager import (
        normalizar_nombre_clave,
        calcular_lotes_terminados_disponibles,
    )

    if df_r is None or df_r.empty:
        return pd.DataFrame()

    df_act = df_r.copy()
    if "Archivada" in df_act.columns:
        df_act = df_act[df_act["Archivada"].astype(str).str.strip().str.lower() != "true"]

    # Preparar stock por lote reutilizando el cálculo unificado (sin errores de coma flotante)
    df_lotes_disp = calcular_lotes_terminados_disponibles(df_lp, df_v, df_r, incluir_archivados=False)
    lotes_por_id = {}
    lotes_por_nom = {}
    if df_lotes_disp is not None and not df_lotes_disp.empty:
        for _, row in df_lotes_disp.iterrows():
            env_disp = int(row.get("Envases_Disponibles", 0))
            kg_disp = float(row.get("KG_Disponibles", 0.0))
            if env_disp <= 0 and kg_disp <= 0.0005:
                continue
            rid = str(row.get("Id_Receta", "")).strip()
            nom_k = normalizar_nombre_clave(row.get("Producto", ""))
            lote_cod = str(row.get("Lote_Produccion", "")).strip()
            costo_kg = float(row.get("Costo_Unitario_KG", 0.0))

            target_dict = lotes_por_id if rid else lotes_por_nom
            target_key = rid if rid else nom_k
            bucket = target_dict.setdefault(target_key, {"env": 0, "kg": 0.0, "lotes": [], "costos": []})
            bucket["env"] += env_disp
            bucket["kg"] += kg_disp
            bucket["lotes"].append(f"{lote_cod} ({env_disp})")
            if costo_kg > 0:
                bucket["costos"].append(costo_kg)

    filas = []
    for _, r in df_act.iterrows():
        rid_num = int(_to_float(r.get("Id", 0)))
        rid = str(rid_num) if rid_num > 0 else str(r.get("Id", "")).strip()
        nom = str(r.get("Nombre", "")).strip()
        if not nom:
            continue
        cod = str(r.get("Codigo", "")).strip()
        gramaje = int(_to_float(r.get("Gramaje_Venta", 0)))
        precio_vta = _to_float(r.get("Precio_Venta", 0.0))
        vis_b2b = str(r.get("Visible_B2B", "")).strip().upper() in ("1", "TRUE", "SI", "SÍ", "YES")

        fam_ord, fam_plain, fam_emoji = clasificar_familia_producto(nom)
        info_lote = lotes_por_id.get(rid) or lotes_por_nom.get(normalizar_nombre_clave(nom)) or {"env": 0, "kg": 0.0, "lotes": [], "costos": []}
        stock_env = int(info_lote["env"])
        stock_kg = round(float(info_lote["kg"]), 2)
        detalle_lotes = ", ".join(info_lote["lotes"]) if info_lote["lotes"] else "Sin lote activo"
        costo_ref = round(sum(info_lote["costos"]) / len(info_lote["costos"]), 2) if info_lote["costos"] else 0.0

        if stock_env <= 0:
            estado = "🔴 Sin Stock"
        elif stock_env < 10:
            estado = "🟡 Bajo (<10)"
        else:
            estado = "🟢 OK"

        filas.append({
            "Id_Receta": rid,
            "Orden_Familia": fam_ord,
            "Familia": fam_emoji,
            "Familia_Plain": fam_plain,
            "Codigo": cod,
            "Producto": nom,
            "Gramaje_g": gramaje,
            "Precio_Venta": round(precio_vta, 2),
            "Costo_KG_Ref": costo_ref,
            "Stock_ERP_Envases": stock_env,
            "Stock_ERP_KG": stock_kg,
            "Lotes_ERP": detalle_lotes,
            "Estado": estado,
            "B2B": "Sí" if vis_b2b else "No",
        })

    df_out = pd.DataFrame(filas)
    if not df_out.empty:
        df_out = df_out.sort_values(["Orden_Familia", "Producto"], kind="mergesort").reset_index(drop=True)
    return df_out


def parsear_csv_conteo_celular(raw_bytes, df_ctrl):
    """
    Lee el archivo CSV exportado desde la Web-App del celular (separado por ';' o ',')
    y devuelve ({id_receta: {"envases": int, "granel_g": int, "total_env": int}}, cantidad_leida, errores).
    Mantiene retrocompatibilidad con CSVs antiguos que solo traían Conteo_Real.
    """
    import csv
    from modules.data_manager import normalizar_nombre_clave

    texto = None
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            texto = raw_bytes.decode(enc)
            break
        except Exception:
            continue
    if not texto or not texto.strip():
        return {}, 0, "El archivo CSV está vacío."

    sample = "\n".join(texto.splitlines()[:5])
    sep = ";" if sample.count(";") >= sample.count(",") else ","
    reader = csv.DictReader(io.StringIO(texto), delimiter=sep)
    if not reader.fieldnames:
        return {}, 0, "No se detectaron columnas válidas en el CSV."

    # Mapear columnas tolerando nombres de cabecera con espacios o tildes
    fields_map = {_norm_txt(f).replace(" ", "_"): f for f in reader.fieldnames if f}
    col_id = fields_map.get("id_receta")
    col_cod = fields_map.get("codigo")
    col_prod = fields_map.get("producto")
    col_env = fields_map.get("envases_armados") or fields_map.get("envases")
    col_gran = fields_map.get("granel_g") or fields_map.get("granel")
    col_real = fields_map.get("conteo_real") or fields_map.get("cant_envasada_real") or fields_map.get("real")
    if not col_real and not col_env and not col_gran:
        return {}, 0, "No se encontró ninguna columna de conteo ('Conteo_Real', 'Envases_Armados' o 'Granel_g')."

    by_id = set()
    by_cod = {}
    by_nom = {}
    gram_by_id = {}
    if df_ctrl is not None and not df_ctrl.empty:
        for _, r in df_ctrl.iterrows():
            rid = str(r["Id_Receta"]).strip()
            if rid:
                by_id.add(rid)
                g_val = _to_float(r.get("Gramaje_g", 100.0), 100.0)
                gram_by_id[rid] = g_val if g_val > 0 else 100.0
            c_norm = _norm_txt(r.get("Codigo", ""))
            p_norm = normalizar_nombre_clave(r.get("Producto", ""))
            if c_norm and c_norm not in by_cod:
                by_cod[c_norm] = rid
            if p_norm:
                by_nom[p_norm] = rid

    conteos = {}
    for row in reader:
        raw_env = row.get(col_env, "") if col_env else ""
        raw_gran = row.get(col_gran, "") if col_gran else ""
        raw_real = row.get(col_real, "") if col_real else ""

        tiene_env_gran = (str(raw_env or "").strip() != "" or str(raw_gran or "").strip() != "")
        tiene_real = str(raw_real or "").strip() != ""
        if not tiene_env_gran and not tiene_real:
            continue

        rid = None
        if col_id:
            cand_id = str(row.get(col_id, "")).strip()
            if cand_id in by_id:
                rid = cand_id
        if not rid and col_prod:
            rid = by_nom.get(normalizar_nombre_clave(row.get(col_prod, "")))
        if not rid and col_cod:
            rid = by_cod.get(_norm_txt(row.get(col_cod, "")))
        if not rid:
            continue

        gram_eff = gram_by_id.get(rid, 100.0)
        if tiene_env_gran:
            env_arm = int(round(max(0.0, _to_float(raw_env, 0.0))))
            granel_g = int(round(max(0.0, _to_float(raw_gran, 0.0))))
            total_env = int(round(((env_arm * gram_eff) + granel_g) / gram_eff))
        else:
            env_arm = int(round(max(0.0, _to_float(raw_real, 0.0))))
            granel_g = 0
            total_env = env_arm

        conteos[rid] = {
            "envases": env_arm,
            "granel_g": granel_g,
            "total_env": total_env,
        }

    return conteos, len(conteos), None


def construir_tabla_nivelacion(df_ctrl, conteos_map=None):
    """
    Construye la tabla base para comparar el conteo físico (Envases Armados + Granel en g)
    contra el Stock ERP y calcular faltantes o sobrantes en envases equivalentes.
    """
    if df_ctrl is None or df_ctrl.empty:
        return pd.DataFrame()

    conteos_map = conteos_map or {}
    filas = []
    for _, row in df_ctrl.iterrows():
        rid = str(row.get("Id_Receta", "")).strip()
        stock_erp = int(_to_float(row.get("Stock_ERP_Envases", 0), 0))
        gram_g = int(_to_float(row.get("Gramaje_g", 0), 0))
        gram_eff = gram_g if gram_g > 0 else 100

        contado_csv = rid in conteos_map
        if contado_csv:
            val_csv = conteos_map[rid]
            if isinstance(val_csv, dict):
                env_arm = int(max(0, _to_float(val_csv.get("envases", 0), 0)))
                granel_g = int(max(0, _to_float(val_csv.get("granel_g", 0), 0)))
                conteo_real = int(round(((env_arm * gram_eff) + granel_g) / gram_eff))
            else:
                env_arm = int(max(0, _to_float(val_csv, stock_erp)))
                granel_g = 0
                conteo_real = env_arm
        else:
            env_arm = stock_erp
            granel_g = 0
            conteo_real = stock_erp

        filas.append({
            "Id_Receta": rid,
            "Familia": str(row.get("Familia", "")),
            "Codigo": str(row.get("Codigo", "")),
            "Producto": str(row.get("Producto", "")),
            "Gramaje_g": gram_g,
            "Precio_Venta": round(_to_float(row.get("Precio_Venta", 0.0), 0.0), 2),
            "Costo_KG_Ref": round(_to_float(row.get("Costo_KG_Ref", 0.0), 0.0), 2),
            "Stock_ERP": stock_erp,
            "Envases_Armados": env_arm,
            "Granel_g": granel_g,
            "Conteo_Real": conteo_real,
            "Diferencia": conteo_real - stock_erp,
            "Origen": "📱 CSV Celular" if contado_csv else "ERP actual",
        })
    return pd.DataFrame(filas)


def construir_filas_lotes_ajuste(df_sobrantes, fecha_str=None, ts_slug=None):
    """
    Construye las filas nuevas para 'lotes_produccion' cuando el conteo físico
    supera al stock registrado en la ERP (ajuste positivo de inventario).
    """
    if df_sobrantes is None or df_sobrantes.empty:
        return []
    now = datetime.now()
    if fecha_str is None:
        fecha_str = now.strftime("%Y-%m-%d %H:%M")
    if ts_slug is None:
        ts_slug = now.strftime("%y%m%d%H%M")

    nuevas = []
    for _, r in df_sobrantes.iterrows():
        sobran = int(_to_float(r.get("Sobrante", 0), 0))
        if sobran <= 0:
            continue
        rid_num = _to_float(r.get("Id_Receta", 0), 0.0)
        rid_str = str(int(rid_num)) if rid_num > 0 else "0"
        gramaje = _to_float(r.get("Gramaje_g", 0), 0.0)
        if gramaje <= 0:
            gramaje = 100.0
        kg_adj = round((sobran * gramaje) / 1000.0, 4)
        costo_kg = round(_to_float(r.get("Costo_KG_Ref", 0.0), 0.0), 2)
        nuevas.append({
            "Lote_Produccion": f"L ADJ-{ts_slug}-{rid_str}",
            "Id_Receta": rid_num,
            "Producto": str(r.get("Producto", "")).strip(),
            "Kilos_Producidos": kg_adj,
            "Cantidad_Envases": float(sobran),
            "Gramaje_Por_Envase": float(gramaje),
            "Costo_Total_MateriaPrima": round(kg_adj * costo_kg, 2),
            "Costo_Unitario_KG": costo_kg,
            "Fecha_Produccion": fecha_str,
        })
    return nuevas


def generar_excel_control_stock(df_ctrl, fecha_str=None):
    """Genera los bytes de un Excel (.xlsx) visual agrupado por familia para conteo físico."""
    if openpyxl is None:
        return None
    if fecha_str is None:
        fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Control Visual Stock"
    ws.views.sheetView[0].showGridLines = True

    # Estilos
    f_title = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
    f_sub = Font(name="Calibri", size=10, italic=True, color="555555")
    f_kpi_lbl = Font(name="Calibri", size=9, bold=True, color="6B1D2F")
    f_kpi_val = Font(name="Calibri", size=12, bold=True, color="1F2937")
    f_hdr = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    f_fam = Font(name="Calibri", size=11, bold=True, color="6B1D2F")
    f_data = Font(name="Calibri", size=10, color="111827")
    f_data_b = Font(name="Calibri", size=10, bold=True, color="111827")
    f_input = Font(name="Calibri", size=11, bold=True, color="0F172A")

    fill_burgundy = PatternFill("solid", fgColor="7D1E2E")
    fill_kpi = PatternFill("solid", fgColor="F8F3F0")
    fill_fam = PatternFill("solid", fgColor="EFE5E0")
    fill_input = PatternFill("solid", fgColor="FFF9DB")
    fill_alt = PatternFill("solid", fgColor="FAFAFA")
    fill_zero = PatternFill("solid", fgColor="FEE2E2")
    fill_low = PatternFill("solid", fgColor="FEF3C7")
    fill_ok = PatternFill("solid", fgColor="DCFCE7")

    thin = Side(border_style="thin", color="D1D5DB")
    med = Side(border_style="medium", color="7D1E2E")
    b_cell = Border(left=thin, right=thin, top=thin, bottom=thin)
    b_input = Border(left=med, right=med, top=thin, bottom=thin)

    # Banner superior
    ws.merge_cells("A1:I1")
    ws["A1"] = f"ROJO MALBEC · CONTROL VISUAL DE STOCK (ENVASES + GRANEL) ({fecha_str})"
    ws["A1"].font = f_title
    ws["A1"].fill = fill_burgundy
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:I2")
    ws["A2"] = "Completá las columnas amarillas 'Env. Armados' y/o 'Granel (g)'. El total equivalente y la diferencia se calculan solos."
    ws["A2"].font = f_sub
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 18

    # Encabezados tabla (fila 5)
    headers = [
        "Código", "Producto", "Envase (g)",
        "Stock ERP (Env.)", "Env. Armados", "Granel (g)",
        "Total Real (Env.)", "Diferencia", "Estado ERP / Lotes"
    ]
    row_hdr = 5
    ws.row_dimensions[row_hdr].height = 24
    for col_idx, h in enumerate(headers, start=1):
        c = ws.cell(row=row_hdr, column=col_idx, value=h)
        c.font = f_hdr
        c.fill = fill_burgundy
        c.alignment = Alignment(horizontal="center" if col_idx != 2 else "left", vertical="center", wrap_text=True)
        c.border = b_cell

    cur_row = row_hdr + 1
    first_data_row = None
    last_data_row = None

    if df_ctrl is not None and not df_ctrl.empty:
        for fam_ord in sorted(df_ctrl["Orden_Familia"].unique()):
            sub = df_ctrl[df_ctrl["Orden_Familia"] == fam_ord]
            fam_title = sub["Familia"].iloc[0]
            ws.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=9)
            fc = ws.cell(row=cur_row, column=1, value=f"{fam_title.upper()} ({len(sub)} productos)")
            fc.font = f_fam
            fc.fill = fill_fam
            fc.alignment = Alignment(horizontal="left", vertical="center")
            ws.row_dimensions[cur_row].height = 21
            cur_row += 1

            for idx_item, (_, item) in enumerate(sub.iterrows()):
                if first_data_row is None:
                    first_data_row = cur_row
                last_data_row = cur_row
                ws.row_dimensions[cur_row].height = 22
                row_bg = fill_alt if idx_item % 2 == 1 else PatternFill(fill_type=None)

                c_cod = ws.cell(row=cur_row, column=1, value=item["Codigo"])
                c_nom = ws.cell(row=cur_row, column=2, value=item["Producto"])
                c_gram = ws.cell(row=cur_row, column=3, value=int(item["Gramaje_g"]) if item["Gramaje_g"] > 0 else "")
                c_erp = ws.cell(row=cur_row, column=4, value=int(item["Stock_ERP_Envases"]))
                c_arm = ws.cell(row=cur_row, column=5, value=None)
                c_gran = ws.cell(row=cur_row, column=6, value=None)
                c_real = ws.cell(
                    row=cur_row,
                    column=7,
                    value=f'=IF(AND(E{cur_row}="",F{cur_row}=""),"",ROUND((IF(ISNUMBER(E{cur_row}),E{cur_row},0)*IF(C{cur_row}>0,C{cur_row},100)+IF(ISNUMBER(F{cur_row}),F{cur_row},0))/IF(C{cur_row}>0,C{cur_row},100),0))',
                )
                c_dif = ws.cell(row=cur_row, column=8, value=f'=IF(G{cur_row}="","",G{cur_row}-D{cur_row})')
                c_nota = ws.cell(row=cur_row, column=9, value=f"{item['Estado']} | {item['Lotes_ERP']}")

                for col_i, cell in enumerate([c_cod, c_nom, c_gram, c_erp, c_arm, c_gran, c_real, c_dif, c_nota], start=1):
                    cell.border = b_cell
                    cell.font = f_data_b if col_i in (2, 4, 7, 8) else f_data
                    if col_i in (5, 6):
                        cell.fill = fill_input
                        cell.font = f_input
                        cell.border = b_input
                    elif col_i == 4:
                        if item["Stock_ERP_Envases"] <= 0:
                            cell.fill = fill_zero
                        elif item["Stock_ERP_Envases"] < 10:
                            cell.fill = fill_low
                        else:
                            cell.fill = fill_ok
                    elif row_bg.fill_type:
                        cell.fill = row_bg

                    if col_i in (1, 3, 4, 5, 6, 7, 8):
                        cell.alignment = Alignment(horizontal="center", vertical="center")
                    else:
                        cell.alignment = Alignment(horizontal="left", vertical="center")

                c_erp.number_format = "#,##0"
                c_arm.number_format = "#,##0"
                c_gran.number_format = "#,##0"
                c_real.number_format = "#,##0"
                c_dif.number_format = "+#,##0;-#,##0;0"
                cur_row += 1

    # KPI fila 3 con fórmulas reales
    if first_data_row and last_data_row:
        kpis = [
            ("A3", "Productos Activos", "B3", f"{len(df_ctrl)}"),
            ("C3", "Total Envases ERP", "D3", f"=SUM(D{first_data_row}:D{last_data_row})"),
            ("E3", "Total Real (Env. Eq.)", "G3", f"=SUM(G{first_data_row}:G{last_data_row})"),
        ]
        ws.row_dimensions[3].height = 24
        for lc, lt, vc, vt in kpis:
            ws[lc] = lt
            ws[lc].font = f_kpi_lbl
            ws[lc].fill = fill_kpi
            ws[lc].alignment = Alignment(horizontal="right", vertical="center")
            ws[vc] = int(vt) if vt.isdigit() else vt
            ws[vc].font = f_kpi_val
            ws[vc].fill = fill_kpi
            ws[vc].alignment = Alignment(horizontal="center", vertical="center")
            ws[vc].number_format = "#,##0"
        ws["F3"] = ""
        ws["F3"].fill = fill_kpi
        ws.merge_cells("H3:I3")
        ws["H3"] = "🔴 0 env  🟡 1-9 env  🟢 ≥10 env"
        ws["H3"].font = f_kpi_lbl
        ws["H3"].fill = fill_kpi
        ws["H3"].alignment = Alignment(horizontal="center", vertical="center")

        # Formato condicional para columna Diferencia
        rng_dif = f"H{first_data_row}:H{last_data_row}"
        ws.conditional_formatting.add(rng_dif, CellIsRule(operator="lessThan", formula=["0"], fill=fill_zero, font=Font(bold=True, color="991B1B")))
        ws.conditional_formatting.add(rng_dif, CellIsRule(operator="greaterThan", formula=["0"], fill=fill_ok, font=Font(bold=True, color="166534")))

    ws.freeze_panes = "A6"
    widths = {1: 11, 2: 32, 3: 11, 4: 15, 5: 15, 6: 13, 7: 16, 8: 12, 9: 36}
    for col_i, w in widths.items():
        ws.column_dimensions[openpyxl.utils.get_column_letter(col_i)].width = w

    ws.page_setup.orientation = ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def generar_pdf_control_stock(df_ctrl, fecha_str=None):
    """Genera una planilla A4 PDF imprimible agrupada por familia con casillero grande de conteo."""
    if FPDF is None:
        return None
    if fecha_str is None:
        fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=12)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(190, 7, clean_pdf_text("ROJO MALBEC - CONTROL VISUAL DE STOCK ENVASADO"), ln=True, align="C")
    pdf.set_font("Helvetica", "", 9.5)
    pdf.cell(190, 5, clean_pdf_text(f"Fecha de emision: {fecha_str} | Total productos activos: {len(df_ctrl)}"), ln=True, align="C")
    pdf.ln(3)

    def _draw_table_hdr():
        pdf.set_font("Helvetica", "B", 8.5)
        pdf.set_fill_color(125, 30, 46)
        pdf.set_text_color(255, 255, 255)
        pdf.cell(20, 7, "Codigo", 1, 0, "C", True)
        pdf.cell(66, 7, "Producto", 1, 0, "L", True)
        pdf.cell(14, 7, "Env.", 1, 0, "C", True)
        pdf.cell(22, 7, "ERP (Env.)", 1, 0, "C", True)
        pdf.cell(22, 7, "Armados", 1, 0, "C", True)
        pdf.cell(24, 7, "Granel (g)", 1, 0, "C", True)
        pdf.cell(22, 7, "Obs.", 1, 1, "C", True)
        pdf.set_text_color(0, 0, 0)

    _draw_table_hdr()

    if df_ctrl is not None and not df_ctrl.empty:
        for fam_ord in sorted(df_ctrl["Orden_Familia"].unique()):
            sub = df_ctrl[df_ctrl["Orden_Familia"] == fam_ord]
            fam_plain = sub["Familia_Plain"].iloc[0]

            if pdf.get_y() > 265:
                pdf.add_page()
                _draw_table_hdr()

            pdf.set_font("Helvetica", "B", 9.5)
            pdf.set_fill_color(239, 229, 224)
            pdf.cell(190, 6.5, clean_pdf_text(f"{fam_plain.upper()} ({len(sub)} productos)"), 1, 1, "L", True)

            pdf.set_font("Helvetica", "", 8.5)
            for _, item in sub.iterrows():
                if pdf.get_y() > 274:
                    pdf.add_page()
                    _draw_table_hdr()
                    pdf.set_font("Helvetica", "", 8.5)

                stock_env = int(item["Stock_ERP_Envases"])
                gram_str = f"{int(item['Gramaje_g'])} g" if item["Gramaje_g"] > 0 else "-"
                pdf.cell(20, 6.8, clean_pdf_text(item["Codigo"])[:10], 1, 0, "C")
                pdf.cell(66, 6.8, clean_pdf_text(item["Producto"])[:36], 1, 0, "L")
                pdf.cell(14, 6.8, clean_pdf_text(gram_str), 1, 0, "C")
                pdf.cell(22, 6.8, str(stock_env), 1, 0, "C")
                pdf.cell(22, 6.8, "", 1, 0, "C")
                pdf.cell(24, 6.8, "", 1, 0, "C")
                pdf.cell(22, 6.8, "", 1, 1, "C")

    raw = pdf.output()
    return bytes(raw) if isinstance(raw, (bytearray, bytes)) else raw.encode("latin-1")


def generar_html_celular_control_stock(df_ctrl, fecha_str=None):
    """
    Genera una Web-App HTML de un solo archivo optimizada para celular (offline-first).
    Permite tocar +/- o ingresar la cantidad real envasada por producto, autoguardar en el celular,
    comparar contra el ERP y compartir por WhatsApp o CSV.
    """
    if fecha_str is None:
        fecha_str = datetime.now().strftime("%d/%m/%Y %H:%M")

    items_json = []
    if df_ctrl is not None and not df_ctrl.empty:
        for _, r in df_ctrl.iterrows():
            items_json.append({
                "id": str(r["Id_Receta"]),
                "famOrd": int(r["Orden_Familia"]),
                "fam": str(r["Familia"]),
                "famPlain": str(r["Familia_Plain"]),
                "cod": str(r["Codigo"]),
                "nom": str(r["Producto"]),
                "gram": int(r["Gramaje_g"]),
                "erp": int(r["Stock_ERP_Envases"]),
                "lotes": str(r["Lotes_ERP"]),
            })

    payload_json = json.dumps(items_json, ensure_ascii=False).replace("<", "\\u003c")

    html = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<title>Control Visual de Stock — Rojo Malbec</title>
<style>
  :root {{
    --bg: #f6f4f1;
    --card: #ffffff;
    --wine: #7d1e2e;
    --wine-dark: #59121e;
    --text: #1f2937;
    --muted: #6b7280;
    --border: #e5e7eb;
    --ok-bg: #dcfce7; --ok-tx: #166534;
    --warn-bg: #fef3c7; --warn-tx: #92400e;
    --bad-bg: #fee2e2; --bad-tx: #991b1b;
  }}
  * {{ box-sizing: border-box; -webkit-tap-highlight-color: transparent; }}
  body {{
    margin: 0; padding: 0 0 92px 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
    background: var(--bg); color: var(--text);
  }}
  header {{
    position: sticky; top: 0; z-index: 50;
    background: linear-gradient(135deg, var(--wine) 0%, var(--wine-dark) 100%);
    color: #fff; padding: 12px 14px 10px 14px;
    box-shadow: 0 2px 10px rgba(0,0,0,.15);
  }}
  .h-top {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; }}
  .h-title {{ font-size: 17px; font-weight: 800; letter-spacing: .2px; }}
  .h-sub {{ font-size: 11px; opacity: .88; margin-top: 2px; }}
  .kpis {{
    display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px;
    margin-top: 10px;
  }}
  .kpi {{
    background: rgba(255,255,255,.14); border-radius: 8px;
    padding: 6px 8px; text-align: center;
  }}
  .kpi-v {{ font-size: 16px; font-weight: 800; line-height: 1.1; }}
  .kpi-l {{ font-size: 10px; opacity: .9; margin-top: 2px; }}

  .controls {{
    padding: 10px 12px 4px 12px; max-width: 620px; margin: 0 auto;
  }}
  .search-box {{
    width: 100%; padding: 11px 14px; font-size: 15px;
    border: 1px solid #d1d5db; border-radius: 10px;
    background: #fff; outline: none;
  }}
  .search-box:focus {{ border-color: var(--wine); box-shadow: 0 0 0 2px rgba(125,30,46,.15); }}

  .chips {{
    display: flex; gap: 6px; overflow-x: auto; padding: 8px 0 4px 0;
    scrollbar-width: none;
  }}
  .chips::-webkit-scrollbar {{ display: none; }}
  .chip {{
    flex: 0 0 auto; border: 1px solid #d1d5db; background: #fff;
    color: var(--text); border-radius: 999px; padding: 7px 12px;
    font-size: 13px; font-weight: 600; cursor: pointer;
  }}
  .chip.active {{
    background: var(--wine); color: #fff; border-color: var(--wine);
  }}

  .list {{ padding: 4px 12px; max-width: 620px; margin: 0 auto; }}
  .fam-sep {{
    margin: 12px 0 6px 2px; font-size: 13px; font-weight: 800;
    color: var(--wine); text-transform: uppercase; letter-spacing: .5px;
  }}
  .card {{
    background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 11px 12px; margin-bottom: 9px;
    box-shadow: 0 1px 3px rgba(0,0,0,.04);
    border-left: 5px solid #cbd5e1;
  }}
  .card.counted {{ border-left-color: #16a34a; background: #fcfffd; }}
  .card.diff-neg {{ border-left-color: #dc2626; }}
  .card.diff-pos {{ border-left-color: #2563eb; }}

  .c-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; }}
  .c-name {{ font-size: 15px; font-weight: 700; color: #111827; line-height: 1.2; }}
  .c-meta {{ font-size: 11.5px; color: var(--muted); margin-top: 3px; }}
  .badge {{
    flex: 0 0 auto; font-size: 11.5px; font-weight: 700;
    padding: 4px 8px; border-radius: 999px; white-space: nowrap;
  }}
  .b-ok {{ background: var(--ok-bg); color: var(--ok-tx); }}
  .b-low {{ background: var(--warn-bg); color: var(--warn-tx); }}
  .b-zero {{ background: var(--bad-bg); color: var(--bad-tx); }}

  .c-row {{
    display: flex; align-items: center; gap: 6px; margin-top: 10px;
  }}
  .btn-step {{
    height: 44px; min-width: 44px; padding: 0 8px;
    border-radius: 10px; border: 1px solid #d1d5db;
    background: #f9fafb; font-size: 16px; font-weight: 800;
    color: #111827; cursor: pointer;
  }}
  .btn-step:active {{ background: #e5e7eb; transform: scale(.97); }}
  .btn-eq {{
    height: 44px; padding: 0 10px; border-radius: 10px;
    border: 1px solid #d6c7be; background: #f8f3f0;
    color: var(--wine); font-size: 12px; font-weight: 700; cursor: pointer;
    white-space: nowrap;
  }}
  .qty-inp {{
    flex: 1; min-width: 58px; height: 44px;
    border: 2px solid #cbd5e1; border-radius: 10px;
    text-align: center; font-size: 19px; font-weight: 800;
    color: #111827; background: #fffdf5; outline: none;
  }}
  .qty-inp:focus {{ border-color: var(--wine); background: #fff; }}
  .c-subrow-lbl {{ font-size: 11px; font-weight: 700; color: #6b7280; margin-top: 8px; margin-bottom: -4px; }}
  .g-row {{
    display: flex; align-items: center; justify-content: space-between; gap: 8px;
    margin-top: 8px; padding-top: 8px; border-top: 1px dashed #e5e7eb;
  }}
  .g-lbl {{ font-size: 12.5px; font-weight: 700; color: #374151; white-space: nowrap; }}
  .g-inp {{
    flex: 1; min-width: 82px; height: 40px;
    border: 2px solid #cbd5e1; border-radius: 10px;
    text-align: center; font-size: 17px; font-weight: 800;
    color: #111827; background: #f8fafc; outline: none; padding: 0 8px;
  }}
  .g-inp:focus {{ border-color: var(--wine); background: #fff; }}
  .g-eqv {{ font-size: 12px; font-weight: 700; color: var(--wine); min-width: 68px; text-align: right; }}
  .c-foot {{
    display: flex; justify-content: space-between; align-items: center;
    margin-top: 6px; font-size: 12px; min-height: 16px;
  }}
  .dif-tag {{ font-weight: 700; }}
  .dif-ok {{ color: #166534; }}
  .dif-neg {{ color: #b91c1c; }}
  .dif-pos {{ color: #1d4ed8; }}

  .bottom-bar {{
    position: fixed; bottom: 0; left: 0; right: 0; z-index: 60;
    background: #fff; border-top: 1px solid #e5e7eb;
    padding: 10px 12px; box-shadow: 0 -2px 10px rgba(0,0,0,.08);
    display: flex; gap: 8px; justify-content: center;
  }}
  .b-inner {{
    width: 100%; max-width: 620px; display: flex; gap: 8px;
  }}
  .btn-wa {{
    flex: 2; height: 46px; border: none; border-radius: 10px;
    background: #16a34a; color: #fff; font-size: 14px; font-weight: 800;
    cursor: pointer;
  }}
  .btn-csv {{
    flex: 1.2; height: 46px; border: none; border-radius: 10px;
    background: var(--wine); color: #fff; font-size: 13px; font-weight: 700;
    cursor: pointer;
  }}
  .btn-rst {{
    height: 46px; padding: 0 12px; border: 1px solid #d1d5db;
    border-radius: 10px; background: #fff; color: #6b7280;
    font-size: 13px; font-weight: 700; cursor: pointer;
  }}
</style>
</head>
<body>

<header>
  <div class="h-top">
    <div>
      <div class="h-title">🍷 Rojo Malbec · Conteo Visual</div>
      <div class="h-sub">Snapshot ERP: {fecha_str} · Autoguardado local en tu celular</div>
    </div>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="kpi-v" id="kpiCounted">0 / 0</div><div class="kpi-l">Contados</div></div>
    <div class="kpi"><div class="kpi-v" id="kpiTotalReal">0</div><div class="kpi-l">Env. Contados</div></div>
    <div class="kpi"><div class="kpi-v" id="kpiTotalErp">0</div><div class="kpi-l">Env. ERP</div></div>
  </div>
</header>

<div class="controls">
  <input id="searchInput" class="search-box" type="search" placeholder="🔍 Buscar producto o código..." oninput="renderList()">
  <div class="chips" id="famChips">
    <button class="chip active" onclick="setFilter('ALL', this)">🏠 Todos</button>
    <button class="chip" onclick="setFilter('1', this)">🧂 Sales</button>
    <button class="chip" onclick="setFilter('2', this)">🌿 Blends</button>
    <button class="chip" onclick="setFilter('3', this)">🌶️ Pimientas</button>
    <button class="chip" onclick="setFilter('4', this)">🍵 Tés</button>
    <button class="chip" onclick="setFilter('PENDING', this)">⏳ Faltan Contar</button>
    <button class="chip" onclick="setFilter('DIFF', this)">⚠️ Con Diferencia</button>
  </div>
</div>

<div class="list" id="productList"></div>

<div class="bottom-bar">
  <div class="b-inner">
    <button class="btn-wa" onclick="sendWhatsApp()">📲 Enviar WhatsApp</button>
    <button class="btn-csv" onclick="downloadCSV()">📥 Excel/CSV</button>
    <button class="btn-rst" onclick="resetCounts()" title="Limpiar todo">🗑️</button>
  </div>
</div>

<script>
const ITEMS = {payload_json};
const STORAGE_KEY = "rojomalbec_conteo_visual_v1";
const STORAGE_KEY_BULK = "rojomalbec_conteo_granel_v1";
let counts = {{}};
let bulk = {{}};
try {{
  const saved = localStorage.getItem(STORAGE_KEY);
  if (saved) counts = JSON.parse(saved) || {{}};
}} catch(e) {{ counts = {{}}; }}
try {{
  const savedB = localStorage.getItem(STORAGE_KEY_BULK);
  if (savedB) bulk = JSON.parse(savedB) || {{}};
}} catch(e) {{ bulk = {{}}; }}

let activeFilter = "ALL";

function isCounted(id) {{
  return counts[id] !== undefined || bulk[id] !== undefined;
}}

function getGramEff(item) {{
  return item && item.gram > 0 ? item.gram : 100;
}}

function getParts(id) {{
  const env = counts[id] !== undefined ? (parseInt(counts[id], 10) || 0) : 0;
  const grn = bulk[id] !== undefined ? (parseInt(bulk[id], 10) || 0) : 0;
  return {{ env, grn }};
}}

function getTotalEnv(item) {{
  const {{ env, grn }} = getParts(item.id);
  const gramEff = getGramEff(item);
  return Math.round(((env * gramEff) + grn) / gramEff);
}}

function fmtNum(n) {{
  return Number(n || 0).toLocaleString("es-AR");
}}

function saveCounts() {{
  try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(counts)); }} catch(e) {{}}
  try {{ localStorage.setItem(STORAGE_KEY_BULK, JSON.stringify(bulk)); }} catch(e) {{}}
  updateKpis();
}}

function setFilter(f, btn) {{
  activeFilter = f;
  document.querySelectorAll(".chip").forEach(c => c.classList.remove("active"));
  btn.classList.add("active");
  renderList();
}}

function stepQty(id, delta) {{
  const cur = counts[id] === undefined || counts[id] === "" ? 0 : parseInt(counts[id], 10);
  const nxt = Math.max(0, (isNaN(cur) ? 0 : cur) + delta);
  counts[id] = nxt;
  const inp = document.getElementById("inp_" + id);
  if (inp) inp.value = nxt;
  saveCounts();
  refreshCardVisual(id);
}}

function setExactErp(id, erpVal) {{
  counts[id] = erpVal;
  delete bulk[id];
  const inp = document.getElementById("inp_" + id);
  if (inp) inp.value = erpVal;
  const grnInp = document.getElementById("grn_" + id);
  if (grnInp) grnInp.value = "";
  saveCounts();
  refreshCardVisual(id);
}}

function onTypeQty(id, val) {{
  if (val === "" || val === null) {{
    delete counts[id];
  }} else {{
    const n = parseInt(val, 10);
    counts[id] = isNaN(n) ? 0 : Math.max(0, n);
  }}
  saveCounts();
  refreshCardVisual(id);
}}

function onTypeGranel(id, val) {{
  if (val === "" || val === null) {{
    delete bulk[id];
  }} else {{
    const n = parseInt(val, 10);
    bulk[id] = isNaN(n) ? 0 : Math.max(0, n);
  }}
  saveCounts();
  refreshCardVisual(id);
}}

function refreshCardVisual(id) {{
  const item = ITEMS.find(x => x.id === id);
  const card = document.getElementById("card_" + id);
  const foot = document.getElementById("dif_" + id);
  const geq = document.getElementById("geq_" + id);
  if (!item || !card || !foot) return;

  const gramEff = getGramEff(item);
  const {{ env, grn }} = getParts(id);
  if (geq) {{
    const eqGr = Math.round(grn / gramEff);
    geq.textContent = grn > 0 ? `+${{eqGr}} env` : "";
  }}

  card.classList.remove("counted", "diff-neg", "diff-pos");
  if (!isCounted(id)) {{
    foot.innerHTML = "<span style='color:#9ca3af'>Sin contar (frascos ni granel)</span>";
    return;
  }}

  const real = getTotalEnv(item);
  const totalGr = (env * gramEff) + grn;
  const dif = real - item.erp;
  const resumen = grn > 0 ? `📦 ${{env}} + ⚖️ ${{fmtNum(grn)}}g = <b>${{real}} env</b> · ` : "";

  if (dif === 0) {{
    card.classList.add("counted");
    foot.innerHTML = `<span class='dif-tag dif-ok'>${{resumen}}✅ Coincide con ERP (${{fmtNum(totalGr)}} g)</span>`;
  }} else if (dif < 0) {{
    card.classList.add("counted", "diff-neg");
    foot.innerHTML = `<span class='dif-tag dif-neg'>${{resumen}}📉 Faltan ${{Math.abs(dif)}} env vs ERP</span>`;
  }} else {{
    card.classList.add("counted", "diff-pos");
    foot.innerHTML = `<span class='dif-tag dif-pos'>${{resumen}}📈 Sobran +${{dif}} env vs ERP</span>`;
  }}
}}

function updateKpis() {{
  let countedN = 0;
  let totalReal = 0;
  let totalErp = 0;
  ITEMS.forEach(x => {{
    totalErp += x.erp;
    if (isCounted(x.id)) {{
      countedN += 1;
      totalReal += getTotalEnv(x);
    }}
  }});
  document.getElementById("kpiCounted").textContent = `${{countedN}} / ${{ITEMS.length}}`;
  document.getElementById("kpiTotalReal").textContent = totalReal;
  document.getElementById("kpiTotalErp").textContent = totalErp;
}}

function norm(s) {{
  return (s || "").toLowerCase().normalize("NFD").replace(/[\\u0300-\\u036f]/g, "");
}}

function renderList() {{
  const q = norm(document.getElementById("searchInput").value.trim());
  const container = document.getElementById("productList");
  const filtered = ITEMS.filter(x => {{
    if (q && !norm(x.nom).includes(q) && !norm(x.cod).includes(q)) return false;
    if (activeFilter === "PENDING") return !isCounted(x.id);
    if (activeFilter === "DIFF") return isCounted(x.id) && getTotalEnv(x) !== x.erp;
    if (["1","2","3","4"].includes(activeFilter)) return String(x.famOrd) === activeFilter;
    return true;
  }});

  if (!filtered.length) {{
    container.innerHTML = "<p style='text-align:center;color:#6b7280;margin-top:30px;'>No hay productos en este filtro.</p>";
    updateKpis();
    return;
  }}

  let html = "";
  let lastFam = null;
  filtered.forEach(x => {{
    if (x.fam !== lastFam) {{
      html += `<div class="fam-sep">${{x.fam}}</div>`;
      lastFam = x.fam;
    }}
    const badgeClass = x.erp <= 0 ? "b-zero" : (x.erp < 10 ? "b-low" : "b-ok");
    const valStr = counts[x.id] !== undefined ? counts[x.id] : "";
    const grnStr = bulk[x.id] !== undefined ? bulk[x.id] : "";
    const gramEff = getGramEff(x);
    const gramTxt = x.gram > 0 ? `${{x.gram}} g` : "-";
    const erpGramsTxt = x.erp > 0 ? ` (${{fmtNum(x.erp * gramEff)}} g)` : "";
    html += `
      <div class="card" id="card_${{x.id}}">
        <div class="c-head">
          <div>
            <div class="c-name">${{x.nom}}</div>
            <div class="c-meta">${{x.cod}} · Envase ${{gramTxt}} · ${{x.lotes}}</div>
          </div>
          <span class="badge ${{badgeClass}}">ERP: ${{x.erp}}${{erpGramsTxt}}</span>
        </div>
        <div class="c-subrow-lbl">📦 Frascos / bolsas armados</div>
        <div class="c-row">
          <button class="btn-step" onclick="stepQty('${{x.id}}', -5)">-5</button>
          <button class="btn-step" onclick="stepQty('${{x.id}}', -1)">-1</button>
          <input id="inp_${{x.id}}" class="qty-inp" type="number" inputmode="numeric" min="0" placeholder="0"
                 value="${{valStr}}" oninput="onTypeQty('${{x.id}}', this.value)">
          <button class="btn-step" onclick="stepQty('${{x.id}}', 1)">+1</button>
          <button class="btn-step" onclick="stepQty('${{x.id}}', 5)">+5</button>
          <button class="btn-eq" onclick="setExactErp('${{x.id}}', ${{x.erp}})">=ERP</button>
        </div>
        <div class="g-row">
          <span class="g-lbl">⚖️ Granel neto (g):</span>
          <input id="grn_${{x.id}}" class="g-inp" type="number" inputmode="numeric" min="0" placeholder="0 g"
                 value="${{grnStr}}" oninput="onTypeGranel('${{x.id}}', this.value)">
          <span class="g-eqv" id="geq_${{x.id}}"></span>
        </div>
        <div class="c-foot" id="dif_${{x.id}}"></div>
      </div>`;
  }});

  container.innerHTML = html;
  filtered.forEach(x => refreshCardVisual(x.id));
  updateKpis();
}}

function sendWhatsApp() {{
  const counted = ITEMS.filter(x => isCounted(x.id));
  if (!counted.length) {{
    alert("Todavía no cargaste ningún envase ni granel contado.");
    return;
  }}
  let lines = ["*📦 CONTROL VISUAL DE STOCK · ROJO MALBEC*", `Fecha conteo: ${{new Date().toLocaleDateString('es-AR')}}`, ""];
  let sumReal = 0;
  counted.forEach(x => {{
    const {{ env, grn }} = getParts(x.id);
    const real = getTotalEnv(x);
    const dif = real - x.erp;
    sumReal += real;
    const difStr = dif === 0 ? "OK" : (dif > 0 ? `+${{dif}}` : `${{dif}}`);
    const det = grn > 0 ? `${{env}} arm. + ${{grn}}g granel` : `${{real}} env`;
    lines.push(`• *${{x.nom}}*: ${{real}} env (${{det}} | ERP: ${{x.erp}} | Dif: ${{difStr}})`);
  }});
  lines.push("", `*Total contados:* ${{counted.length}} productos · *Total equivalente:* ${{sumReal}} env.`);
  const url = "https://wa.me/?text=" + encodeURIComponent(lines.join("\\n"));
  window.open(url, "_blank");
}}

function downloadCSV() {{
  const rows = [["Id_Receta","Familia","Codigo","Producto","Envase_g","Stock_ERP","Envases_Armados","Granel_g","Conteo_Real","Diferencia","Lotes_ERP"]];
  ITEMS.forEach(x => {{
    if (!isCounted(x.id)) {{
      rows.push([
        x.id, x.famPlain, x.cod, x.nom, x.gram, x.erp, "", "", "", "", x.lotes
      ].map(v => `"${{String(v).replace(/"/g, '""')}}"`));
      return;
    }}
    const {{ env, grn }} = getParts(x.id);
    const real = getTotalEnv(x);
    const dif = real - x.erp;
    rows.push([
      x.id, x.famPlain, x.cod, x.nom, x.gram, x.erp, env, grn, real, dif, x.lotes
    ].map(v => `"${{String(v).replace(/"/g, '""')}}"`));
  }});
  const csv = "\\uFEFF" + rows.map(r => r.join(";")).join("\\r\\n");
  const blob = new Blob([csv], {{ type: "text/csv;charset=utf-8;" }});
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "Conteo_Stock_RojoMalbec.csv";
  a.click();
}}

function resetCounts() {{
  if (confirm("¿Seguro que querés borrar todos los frascos y gramos ingresados en el celular?")) {{
    counts = {{}};
    bulk = {{}};
    saveCounts();
    renderList();
  }}
}}

renderList();
</script>
</body>
</html>"""
    return html.encode("utf-8")
