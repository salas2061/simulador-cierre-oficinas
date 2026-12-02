"""Extension del mapa: oficinas, ATM y agentes. No modifica la simulacion."""
from pathlib import Path
from html import escape
import unicodedata

import folium
import pandas as pd
import plotly.graph_objects as go

from motor import distancia_haversine

CAMPOS = {
    "ATM": ["ATM", "NOMBRE", "DIVISIÓN", "TRX", "CAPACIDAD", "TIPO"],
    "AGENTES": ["TERMINAL", "COMERCIO", "DIVISIÓN", "TRX"],
}
ESTILOS = {
    "ATM": ("Cajeros ATM", "NOMBRE", "atm_isla1", "blue", "#1478bd", "diamond"),
    "AGENTES": ("Agentes", "COMERCIO", "agente1", "green", "#21865b", "square"),
}


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", str(texto).strip().upper())
    return "".join(c for c in texto if c.isalnum() and not unicodedata.combining(c))


def _numero(serie):
    return pd.to_numeric(serie.astype(str).str.strip().str.replace(",", ".", regex=False), errors="coerce")


def cargar_cercanos(carpeta, canal, origen, radio_km):
    """Devuelve puntos dentro del radio y avisos, sin modificar el Excel."""
    carpeta = Path(carpeta)
    campos = CAMPOS[canal]
    columnas = campos + ["LATITUD", "LONGITUD", "distancia_km"]
    vacio = pd.DataFrame(columns=columnas)
    archivo = next((carpeta / f"{canal}{ext}" for ext in (".xlsx", ".xlsm", ".xls")
                    if (carpeta / f"{canal}{ext}").is_file()), None)
    if archivo is None:
        return vacio, [f"No se encuentra {canal}.xlsx en {carpeta}."]
    try:
        df = pd.read_excel(archivo, dtype=object)
    except Exception as exc:
        return vacio, [f"No se pudo leer {archivo.name}: {exc}"]

    alias = {_normalizar(c): c for c in campos + ["LATITUD", "LONGITUD"]}
    alias.update({"LAT": "LATITUD", "LON": "LONGITUD", "LNG": "LONGITUD", "LONG": "LONGITUD"})
    if canal == "ATM":
        alias["CAPACITY"] = "CAPACIDAD"
    df = df.rename(columns={c: alias.get(_normalizar(c), c) for c in df.columns})
    if df.columns.duplicated().any():
        return vacio, [f"{archivo.name}: hay encabezados duplicados tras normalizarlos."]
    if not {"LATITUD", "LONGITUD"}.issubset(df.columns):
        return vacio, [f"{archivo.name}: se necesitan columnas LATITUD y LONGITUD (o LAT y LON)."]
    avisos = []
    faltantes = [c for c in campos if c not in df.columns]
    if faltantes:
        avisos.append(f"{archivo.name}: faltan columnas {', '.join(faltantes)}; se muestran sin dato.")
        for c in faltantes:
            df[c] = pd.NA
    df["LATITUD"] = _numero(df["LATITUD"])
    df["LONGITUD"] = _numero(df["LONGITUD"])
    validas = df["LATITUD"].between(-90, 90) & df["LONGITUD"].between(-180, 180)
    omitidas = int((~validas).sum())
    if omitidas:
        avisos.append(f"{archivo.name}: {omitidas} registros excluidos por coordenadas inválidas o faltantes.")
    df = df.loc[validas].copy()
    lat0, lon0 = float(origen["LATITUD"]), float(origen["LONGITUD"])
    df["distancia_km"] = [distancia_haversine(lat0, lon0, lat, lon)
                          for lat, lon in zip(df["LATITUD"], df["LONGITUD"])]
    df = df.loc[df["distancia_km"] <= radio_km, columnas]
    return df.sort_values("distancia_km").reset_index(drop=True), avisos


def tabla_canal(df, canal):
    """Vista de resultados; no altera los datos ni redondea el filtro."""
    return df[CAMPOS[canal] + ["distancia_km"]].rename(
        columns={"distancia_km": "DISTANCIA (km)"}).round({"DISTANCIA (km)": 2})


def _texto(valor):
    return "Sin dato" if pd.isna(valor) else escape(str(valor))


def _entero(valor):
    return "Sin dato" if pd.isna(valor) else f"{int(valor):,}".replace(",", ".")


def _icono(carpeta, nombre, color, glyph, tam=28):
    assets = Path(carpeta) / "Assets"
    ruta = next((assets / f"{nombre}{ext}" for ext in (".png", ".PNG", "")
                 if (assets / f"{nombre}{ext}").is_file()), None)
    if ruta is not None:
        return folium.CustomIcon(str(ruta), icon_size=(tam, tam), icon_anchor=(tam // 2, tam // 2))
    return folium.Icon(color=color, icon=glyph)


def _popup(canal, fila):
    return "<br>".join(f"<b>{escape(c)}:</b> {_texto(fila[c])}" for c in CAMPOS[canal]) + \
        f"<br><b>Distancia:</b> {fila['distancia_km']:.2f} km"


def crear_mapa_callejero(origen, receptoras, resumen, atms, agentes, carpeta):
    """Conserva origen, líneas, participaciones y tickets del mapa original."""
    lat0, lon0 = float(origen["LATITUD"]), float(origen["LONGITUD"])
    m = folium.Map(location=[lat0, lon0], zoom_start=12, tiles="OpenStreetMap", control_scale=True)
    folium.Marker([lat0, lon0], tooltip=f"CIERRE: {_texto(origen['OFICINA'])}",
                  popup=f"<b>Oficina a cerrar:</b> {_texto(origen['OFICINA'])}",
                  icon=folium.Icon(color="red", icon="remove-sign")).add_to(m)
    puntos = [[lat0, lon0]]
    resumen_idx = resumen.set_index("codigo") if not resumen.empty else pd.DataFrame()
    capa_of = folium.FeatureGroup(name="Oficinas receptoras").add_to(m)
    for _, rec in receptoras.iterrows():
        lat, lon = float(rec["LATITUD"]), float(rec["LONGITUD"])
        p, cod = float(rec["participacion_pct"]), rec["COD OF"]
        row = resumen_idx.loc[cod] if not resumen_idx.empty else None
        contenido = (f"<b>{_texto(rec['OFICINA'])}</b><br>Código: {_texto(cod)}<br>"
                     f"Distancia: {rec['distancia_km']:.2f} km<br>Participación: {p:.2f}%<br>"
                     f"Tickets VNT recibidos: {_entero(row['ventanilla_recibida']) if row is not None else '—'}<br>"
                     f"Tickets PLT recibidos: {_entero(row['plataforma_recibida']) if row is not None else '—'}")
        folium.PolyLine([[lat0, lon0], [lat, lon]], weight=2, opacity=.45,
                        color="#1478bd", dash_array="6").add_to(capa_of)
        folium.Marker([lat, lon], tooltip=f"{_texto(rec['OFICINA'])} · {p:.1f}%",
                      popup=folium.Popup(contenido, max_width=350),
                      icon=_icono(carpeta, "oficina1", "blue", "home")).add_to(capa_of)
        puntos.append([lat, lon])
    for canal, df in (("ATM", atms), ("AGENTES", agentes)):
        nombre, campo, archivo, color, _, _ = ESTILOS[canal]
        capa = folium.FeatureGroup(name=f"{nombre} ({len(df)})").add_to(m)
        for _, fila in df.iterrows():
            punto = [float(fila["LATITUD"]), float(fila["LONGITUD"])]
            folium.Marker(punto, tooltip=f"{nombre}: {_texto(fila[campo])}",
                          popup=folium.Popup(_popup(canal, fila), max_width=350),
                          icon=_icono(carpeta, archivo, color, "credit-card" if canal == "ATM" else "shopping-cart")).add_to(capa)
            puntos.append(punto)
    folium.LayerControl(collapsed=False).add_to(m)
    if len(puntos) > 1:
        m.fit_bounds(puntos, padding=(35, 35))
    return m


def crear_mapa_sin_conexion(origen, receptoras, atms, agentes):
    """Misma vista de coordenadas que el original, con símbolos por canal."""
    fig = go.Figure()
    lat0, lon0 = float(origen["LATITUD"]), float(origen["LONGITUD"])
    for _, rec in receptoras.iterrows():
        fig.add_trace(go.Scatter(x=[lon0, float(rec["LONGITUD"])], y=[lat0, float(rec["LATITUD"])],
                                 mode="lines", line=dict(color="#b8cfe5", width=1.7, dash="dot"),
                                 showlegend=False, hoverinfo="skip"))
    fig.add_trace(go.Scatter(x=[lon0], y=[lat0], mode="markers+text", name="Oficina a cerrar",
                             text=[str(origen["OFICINA"])], textposition="top center",
                             marker=dict(color="#d72638", size=17, symbol="x"),
                             hovertemplate="<b>CIERRE: %{text}</b><extra></extra>"))
    if not receptoras.empty:
        nombres = receptoras["OFICINA"].astype(str).tolist()
        shares = receptoras["participacion_pct"].tolist()
        hover = [f"{_texto(r['OFICINA'])} (cód. {_texto(r['COD OF'])})<br>{r['distancia_km']:.2f} km · {r['participacion_pct']:.2f}%"
                 for _, r in receptoras.iterrows()]
        fig.add_trace(go.Scatter(x=receptoras["LONGITUD"], y=receptoras["LATITUD"], mode="markers+text",
                                 name="Oficinas receptoras", text=nombres, textposition="bottom center",
                                 textfont=dict(size=10), marker=dict(color="#176fba", size=[14 + p * .16 for p in shares], opacity=.9),
                                 hovertext=hover, hovertemplate="%{hovertext}<extra></extra>"))
    for canal, df in (("ATM", atms), ("AGENTES", agentes)):
        nombre, _, _, _, color, simbolo = ESTILOS[canal]
        if not df.empty:
            fig.add_trace(go.Scatter(x=df["LONGITUD"], y=df["LATITUD"], mode="markers", name=nombre,
                                     marker=dict(color=color, size=14, symbol=simbolo),
                                     hovertext=[_popup(canal, f) for _, f in df.iterrows()],
                                     hovertemplate="%{hovertext}<extra></extra>"))
    fig.update_layout(title="Distribución geográfica sin conexión a servidores cartográficos",
                      xaxis_title="Longitud", yaxis_title="Latitud",
                      xaxis=dict(showgrid=True, gridcolor="#e0e8f3", zeroline=False),
                      yaxis=dict(showgrid=True, gridcolor="#e0e8f3", zeroline=False, scaleanchor="x", scaleratio=1),
                      height=560, margin=dict(l=0, r=0, t=48, b=0), paper_bgcolor="white",
                      plot_bgcolor="#f8fbff", legend=dict(orientation="h", y=1.05))
    return fig
