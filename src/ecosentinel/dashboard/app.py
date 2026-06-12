"""
EcoSentinel Streamlit Dashboard
Run: streamlit run src/ecosentinel/dashboard/app.py
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
import folium
from streamlit_folium import st_folium

from ecosentinel.config import settings
from ecosentinel.database import init_schema, query_analyses, query_change_events
from ecosentinel.ingestion.stac_client import search_scenes, load_bands, load_rgb_preview
from ecosentinel.processing.indices import compute_all
from ecosentinel.ml.change_detection import detect_change
from ecosentinel.ml.carbon_model import estimate_carbon_stock, carbon_sequestration_delta
from ecosentinel.ml.classifier import LandCoverClassifier

settings.ensure_dirs()
init_schema()

st.set_page_config(
    page_title="EcoSentinel",
    page_icon="🌍",
    layout="wide",
    initial_sidebar_state="expanded",
)

# --- Sidebar ---
st.sidebar.title("🌍 EcoSentinel")
st.sidebar.markdown("*AI Environmental Monitoring*")
page = st.sidebar.radio("Navigation", [
    "Scene Explorer",
    "Spectral Analysis",
    "Change Detection",
    "Carbon Tracker",
    "Land Cover",
    "Database",
])

st.sidebar.markdown("---")
st.sidebar.markdown("**Area of Interest**")
aoi_mode = st.sidebar.radio(
    "AOI Source",
    ["🗺️ Map frame", "✏️ Manual coords"],
    help="Map frame: pan/zoom the Scene Explorer map — whatever is in view becomes the AOI.",
)
DEFAULT_BBOX = [-105.5, 39.9, -105.2, 40.1]
if aoi_mode.startswith("✏️"):
    col1, col2 = st.sidebar.columns(2)
    west = col1.number_input("West", value=-105.5, format="%.4f")
    south = col2.number_input("South", value=39.9, format="%.4f")
    east = col1.number_input("East", value=-105.2, format="%.4f")
    north = col2.number_input("North", value=40.1, format="%.4f")
    bbox = [west, south, east, north]
else:
    bbox = st.session_state.get("map_bbox", DEFAULT_BBOX)
    st.sidebar.caption(
        f"From map frame:\n\n"
        f"W {bbox[0]:.4f} | S {bbox[1]:.4f}\n\n"
        f"E {bbox[2]:.4f} | N {bbox[3]:.4f}"
    )

st.sidebar.markdown("**Date Range**")
date_start = st.sidebar.date_input("Start", value=pd.Timestamp("2024-06-01"))
date_end = st.sidebar.date_input("End", value=pd.Timestamp("2024-08-31"))
cloud_max = st.sidebar.slider("Max Cloud Cover %", 0, 100, 20)


def _bands_for_index(index: str) -> list[str]:
    mapping = {
        "ndvi": ["nir", "red"],
        "ndwi": ["green", "nir"],
        "evi": ["nir", "red", "blue"],
        "nbr": ["nir", "swir22"],
        "mndwi": ["green", "swir16"],
        "savi": ["nir", "red"],
    }
    return mapping.get(index, ["nir", "red"])


def make_map(bbox, center_lat=None, center_lon=None):
    clat = center_lat or (bbox[1] + bbox[3]) / 2
    clon = center_lon or (bbox[0] + bbox[2]) / 2
    m = folium.Map(location=[clat, clon], zoom_start=11, tiles="OpenStreetMap")
    folium.Rectangle(
        bounds=[[bbox[1], bbox[0]], [bbox[3], bbox[2]]],
        color="red", fill=True, fill_opacity=0.1,
        popup="Analysis AOI",
    ).add_to(m)
    return m


# ============================================================
if page == "Scene Explorer":
    st.title("🛰️ Scene Explorer")
    if aoi_mode.startswith("🗺️"):
        st.markdown("**Pan / zoom the map — the visible frame is your AOI.** "
                    "Search and previews use whatever is in view.")
    else:
        st.markdown("Using manual AOI coordinates from the sidebar (red rectangle).")

    # --- Date selection for imagery ---
    dcol1, dcol2, dcol3 = st.columns(3)
    date_start = dcol1.date_input("Imagery From", value=pd.Timestamp(str(date_start)), key="se_date_start")
    date_end = dcol2.date_input("Imagery To", value=pd.Timestamp(str(date_end)), key="se_date_end")
    cloud_max = dcol3.slider("Max Cloud %", 0, 100, cloud_max, key="se_cloud")

    # --- Interactive map: the frame IS the AOI ---
    # Wrapped in a fragment: pan/zoom reruns ONLY the map, never the page.
    @st.fragment
    def explorer_map(manual_bbox: list[float]):
        default_center = [(manual_bbox[1] + manual_bbox[3]) / 2,
                          (manual_bbox[0] + manual_bbox[2]) / 2]
        center = st.session_state.get("map_center", default_center)
        zoom = st.session_state.get("map_zoom", 11)
        m = folium.Map(
            location=center,
            zoom_start=zoom,
            tiles="OpenStreetMap",
            min_zoom=2,
            world_copy_jump=True,
        )
        folium.TileLayer(
            tiles="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            attr="Esri World Imagery", name="Esri Satellite", overlay=False,
        ).add_to(m)
        if aoi_mode.startswith("✏️"):
            folium.Rectangle(
                bounds=[[manual_bbox[1], manual_bbox[0]], [manual_bbox[3], manual_bbox[2]]],
                color="red", fill=True, fill_opacity=0.1, popup="Analysis AOI",
            ).add_to(m)
        # Overlay the loaded Sentinel-2 preview directly on the map
        if "preview_img" in st.session_state and "preview_bbox" in st.session_state:
            pb = st.session_state["preview_bbox"]
            folium.raster_layers.ImageOverlay(
                image=st.session_state["preview_img"],
                bounds=[[pb[1], pb[0]], [pb[3], pb[2]]],
                opacity=st.session_state.get("overlay_opacity", 0.9),
                name="Sentinel-2 Preview",
            ).add_to(m)
        folium.LayerControl().add_to(m)

        map_data = st_folium(m, width=900, height=480, key="explorer_map",
                             returned_objects=["bounds", "center", "zoom"])

        # Capture the visible frame as the AOI and remember the view
        if map_data:
            if map_data.get("center"):
                st.session_state["map_center"] = [map_data["center"]["lat"],
                                                  map_data["center"]["lng"]]
            if map_data.get("zoom"):
                st.session_state["map_zoom"] = map_data["zoom"]
            if map_data.get("bounds"):
                b = map_data["bounds"]
                try:
                    st.session_state["map_bbox"] = [
                        round(b["_southWest"]["lng"], 4), round(b["_southWest"]["lat"], 4),
                        round(b["_northEast"]["lng"], 4), round(b["_northEast"]["lat"], 4),
                    ]
                except (KeyError, TypeError):
                    pass

        if aoi_mode.startswith("🗺️"):
            fb = st.session_state.get("map_bbox", manual_bbox)
            st.caption(f"Current frame AOI: W {fb[0]} | S {fb[1]} | E {fb[2]} | N {fb[3]}")

    explorer_map(bbox)
    if aoi_mode.startswith("🗺️"):
        bbox = st.session_state.get("map_bbox", bbox)

    # --- Controls ---
    ctrl1, ctrl2, ctrl3 = st.columns([1, 1, 2])
    do_search = ctrl1.button("🔍 Search Scenes", type="primary")
    preview_res = ctrl2.select_slider(
        "Preview Resolution (m)", options=[10, 20, 60, 120], value=60,
        help="10m = sharpest, slowest. 120m = fastest.",
    )
    st.session_state["overlay_opacity"] = ctrl3.slider(
        "Overlay Opacity", 0.0, 1.0, 0.9, 0.05,
        help="Blend the Sentinel-2 overlay with the basemap.",
    )

    if do_search:
        with st.spinner("Querying STAC catalog…"):
            try:
                scenes = search_scenes(
                    bbox=bbox,
                    date_start=str(date_start),
                    date_end=str(date_end),
                    max_cloud_cover=cloud_max,
                    max_items=10,
                )
                st.session_state["scenes"] = scenes
                st.session_state["scenes_bbox"] = bbox
            except Exception as e:
                st.error(f"STAC search failed: {e}")

    scenes = st.session_state.get("scenes", [])
    if scenes:
        st.success(f"Found **{len(scenes)}** scenes")
        df = pd.DataFrame([{
            "Scene ID": s.scene_id,
            "Date": s.datetime.strftime("%Y-%m-%d"),
            "Cloud Cover %": round(s.cloud_cover, 1),
        } for s in scenes])

        col_table, col_chart = st.columns([1, 1])
        col_table.dataframe(df, use_container_width=True)
        with col_chart:
            fig = px.bar(df, x="Date", y="Cloud Cover %", title="Cloud Cover by Date",
                         color="Cloud Cover %", color_continuous_scale="RdYlGn_r")
            st.plotly_chart(fig, use_container_width=True)

        scene_labels = {f"{s.datetime.strftime('%Y-%m-%d')} | ☁️ {s.cloud_cover:.1f}% | {s.scene_id}": s
                        for s in scenes}
        selected_label = st.selectbox("Scene to preview", list(scene_labels.keys()))
        if st.button("🖼️ Load Imagery onto Map", type="primary", key="load_preview"):
            sel = scene_labels[selected_label]
            search_bbox = st.session_state.get("scenes_bbox", bbox)
            with st.spinner(f"Streaming true-color imagery at {preview_res}m…"):
                try:
                    img, img_bounds = load_rgb_preview(sel, bbox=search_bbox, resolution=preview_res)
                    st.session_state["preview_img"] = img
                    st.session_state["preview_bbox"] = img_bounds
                    st.session_state["preview_caption"] = (
                        f"{sel.scene_id} | {sel.datetime.strftime('%Y-%m-%d')} | "
                        f"{preview_res}m | {img.shape[1]}×{img.shape[0]} px"
                    )
                    st.rerun()  # re-render map with the overlay
                except Exception as e:
                    st.error(f"Preview failed: {e}")

        if "preview_img" in st.session_state:
            st.caption(f"Overlaid on map: {st.session_state.get('preview_caption', '')}")
            with st.expander("Standalone preview image"):
                st.image(st.session_state["preview_img"],
                         caption=st.session_state.get("preview_caption", ""),
                         use_container_width=True)
    else:
        st.info("Position the map over your area, then click **Search Scenes**.")


# ============================================================
elif page == "Spectral Analysis":
    st.title("📊 Spectral Index Analysis")
    indices_sel = st.multiselect(
        "Indices to compute",
        ["ndvi", "ndwi", "evi", "savi", "nbr", "mndwi"],
        default=["ndvi", "ndwi"],
    )
    resolution = st.select_slider("Resolution (m)", [10, 20, 60], value=60)

    if st.button("Run Analysis", type="primary"):
        with st.spinner("Fetching scene and computing indices…"):
            try:
                scenes = search_scenes(bbox=bbox, date_start=str(date_start),
                                       date_end=str(date_end), max_cloud_cover=cloud_max, max_items=1)
                if not scenes:
                    st.warning("No scenes found. Try different dates or increase cloud cover limit.")
                    st.stop()
                scene = scenes[0]
                bands_needed = list({b for idx in indices_sel for b in _bands_for_index(idx)})
                ds = load_bands(scene, bands=bands_needed, bbox=bbox, resolution=resolution)
                all_idx = compute_all(ds)
                st.session_state["ds"] = ds
                st.session_state["all_idx"] = all_idx
                st.session_state["scene"] = scene
                st.success(f"Scene: `{scene.scene_id}` | {scene.datetime.strftime('%Y-%m-%d')} | ☁️ {scene.cloud_cover:.1f}%")
            except Exception as e:
                st.error(f"Analysis failed: {e}")

    if "all_idx" in st.session_state:
        all_idx = st.session_state["all_idx"]
        for idx_name in indices_sel:
            if idx_name not in all_idx:
                continue
            arr = all_idx[idx_name].values
            valid = arr[~np.isnan(arr)]
            col1, col2, col3, col4 = st.columns(4)
            col1.metric(f"{idx_name.upper()} Mean", f"{np.mean(valid):.3f}")
            col2.metric("Std Dev", f"{np.std(valid):.3f}")
            col3.metric("Min", f"{np.min(valid):.3f}")
            col4.metric("Max", f"{np.max(valid):.3f}")

            fig = go.Figure()
            fig.add_trace(go.Heatmap(
                z=arr,
                colorscale="RdYlGn" if idx_name in ["ndvi", "evi", "savi"] else "Blues",
                zmin=-1, zmax=1,
                colorbar=dict(title=idx_name.upper()),
            ))
            fig.update_layout(title=f"{idx_name.upper()} Spatial Map", height=350)
            st.plotly_chart(fig, use_container_width=True)

            fig2 = px.histogram(x=valid, nbins=80, title=f"{idx_name.upper()} Distribution",
                                labels={"x": idx_name.upper(), "y": "Pixel Count"},
                                color_discrete_sequence=["#2ecc71"])
            st.plotly_chart(fig2, use_container_width=True)


# ============================================================
elif page == "Change Detection":
    st.title("🔄 Land Change Detection")
    st.markdown("Compare vegetation/water indices between two time periods.")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Before Period**")
        before_start = st.date_input("Before Start", value=pd.Timestamp("2023-06-01"), key="b_start")
        before_end = st.date_input("Before End", value=pd.Timestamp("2023-08-31"), key="b_end")
    with col2:
        st.markdown("**After Period**")
        after_start = st.date_input("After Start", value=pd.Timestamp("2024-06-01"), key="a_start")
        after_end = st.date_input("After End", value=pd.Timestamp("2024-08-31"), key="a_end")

    change_index = st.selectbox("Index", ["ndvi", "ndwi", "nbr"])

    if st.button("Detect Change", type="primary"):
        with st.spinner("Loading two scenes and computing change…"):
            try:
                before_scenes = search_scenes(bbox=bbox, date_start=str(before_start),
                                              date_end=str(before_end), max_cloud_cover=cloud_max, max_items=1)
                after_scenes = search_scenes(bbox=bbox, date_start=str(after_start),
                                             date_end=str(after_end), max_cloud_cover=cloud_max, max_items=1)
                if not before_scenes or not after_scenes:
                    st.error("Could not find scenes for both periods.")
                    st.stop()
                bands = _bands_for_index(change_index)
                ds_b = load_bands(before_scenes[0], bands=bands, bbox=bbox, resolution=60)
                ds_a = load_bands(after_scenes[0], bands=bands, bbox=bbox, resolution=60)
                result = detect_change(ds_b, ds_a, index=change_index)
                st.session_state["change_result"] = result
                st.session_state["before_scene"] = before_scenes[0]
                st.session_state["after_scene"] = after_scenes[0]
            except Exception as e:
                st.error(f"Change detection failed: {e}")

    if "change_result" in st.session_state:
        r = st.session_state["change_result"]
        severity_colors = {"critical": "🔴", "high": "🟠", "moderate": "🟡", "low": "🟢", "minimal": "⚪"}
        st.markdown(f"### Severity: {severity_colors.get(r.severity, '')} **{r.severity.upper()}**")

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Mean Δ" + change_index.upper(), f"{r.mean_change:+.4f}")
        m2.metric("Loss Area (km²)", f"{r.area_loss_km2:.4f}")
        m3.metric("Gain Area (km²)", f"{r.area_gain_km2:.4f}")
        m4.metric("% Significant Loss", f"{r.pct_significant_loss:.1f}%")

        fig = go.Figure()
        fig.add_trace(go.Heatmap(
            z=r.delta,
            colorscale="RdYlGn",
            zmid=0,
            colorbar=dict(title=f"Δ{change_index.upper()}"),
        ))
        fig.update_layout(title=f"Change Map: {change_index.upper()}", height=400)
        st.plotly_chart(fig, use_container_width=True)

        st.markdown("#### 🖼️ Before / After Imagery")
        cd_res = st.select_slider("Preview Resolution (m)", options=[10, 20, 60, 120],
                                  value=60, key="cd_res")
        if st.button("Load Before/After Previews", key="cd_preview"):
            bs = st.session_state.get("before_scene")
            as_ = st.session_state.get("after_scene")
            if bs and as_:
                with st.spinner("Streaming both scenes…"):
                    try:
                        img_b, _ = load_rgb_preview(bs, bbox=bbox, resolution=cd_res)
                        img_a, _ = load_rgb_preview(as_, bbox=bbox, resolution=cd_res)
                        st.session_state["cd_img_before"] = (img_b, bs.datetime.strftime("%Y-%m-%d"))
                        st.session_state["cd_img_after"] = (img_a, as_.datetime.strftime("%Y-%m-%d"))
                    except Exception as e:
                        st.error(f"Preview failed: {e}")
        if "cd_img_before" in st.session_state:
            img_b, date_b = st.session_state["cd_img_before"]
            img_a, date_a = st.session_state["cd_img_after"]
            pcol1, pcol2 = st.columns(2)
            pcol1.image(img_b, caption=f"Before — {date_b}", use_container_width=True)
            pcol2.image(img_a, caption=f"After — {date_a}", use_container_width=True)


# ============================================================
elif page == "Carbon Tracker":
    st.title("🌳 Carbon Stock Tracker")
    st.markdown("Estimate aboveground biomass carbon using NDVI-based empirical model.")

    col1, col2 = st.columns(2)
    with col1:
        c_before_start = st.date_input("Before Start", value=pd.Timestamp("2023-06-01"), key="cb_start")
        c_before_end = st.date_input("Before End", value=pd.Timestamp("2023-08-31"), key="cb_end")
    with col2:
        c_after_start = st.date_input("After Start", value=pd.Timestamp("2024-06-01"), key="ca_start")
        c_after_end = st.date_input("After End", value=pd.Timestamp("2024-08-31"), key="ca_end")

    if st.button("Estimate Carbon", type="primary"):
        with st.spinner("Computing carbon stocks…"):
            try:
                bs = search_scenes(bbox=bbox, date_start=str(c_before_start),
                                   date_end=str(c_before_end), max_cloud_cover=cloud_max, max_items=1)
                as_ = search_scenes(bbox=bbox, date_start=str(c_after_start),
                                    date_end=str(c_after_end), max_cloud_cover=cloud_max, max_items=1)
                if not bs or not as_:
                    st.error("Not enough scenes found.")
                    st.stop()
                bands = ["nir", "red", "blue"]
                ds_b = load_bands(bs[0], bands=bands, bbox=bbox, resolution=60)
                ds_a = load_bands(as_[0], bands=bands, bbox=bbox, resolution=60)
                result = carbon_sequestration_delta(ds_b, ds_a)
                carbon_map = estimate_carbon_stock(ds_a).values
                st.session_state["carbon_result"] = result
                st.session_state["carbon_map"] = carbon_map
            except Exception as e:
                st.error(f"Carbon estimation failed: {e}")

    if "carbon_result" in st.session_state:
        r = st.session_state["carbon_result"]
        trend_icon = "📈" if r["trend"] == "sequestration" else "📉"
        st.markdown(f"### Trend: {trend_icon} **{r['trend'].upper()}**")

        m1, m2, m3 = st.columns(3)
        m1.metric("Carbon Before (Mg C)", f"{r['total_carbon_before_Mg']:,.1f}")
        m2.metric("Carbon After (Mg C)", f"{r['total_carbon_after_Mg']:,.1f}")
        m3.metric("Net Change (Mg C)", f"{r['net_carbon_change_Mg']:+,.1f}")

        st.metric("CO₂ Equivalent Change (Mg)", f"{r['co2_equivalent_change_Mg']:+,.1f}")

        carbon_map = st.session_state.get("carbon_map")
        if carbon_map is not None:
            fig = go.Figure(go.Heatmap(
                z=carbon_map,
                colorscale="Greens",
                colorbar=dict(title="Mg C/ha"),
            ))
            fig.update_layout(title="Carbon Density Map", height=400)
            st.plotly_chart(fig, use_container_width=True)


# ============================================================
elif page == "Land Cover":
    st.title("🗺️ Land Cover Classification")
    st.markdown("Random Forest classifier trained on Sentinel-2 spectral signatures.")

    if st.button("Train Classifier + Classify Scene", type="primary"):
        with st.spinner("Training Random Forest on spectral library…"):
            try:
                clf = LandCoverClassifier()
                report = clf.train_on_synthetic(n_samples_per_class=600)
                clf.save()
                st.success(f"Classifier trained! OA: **{report['accuracy']:.2%}**")
                st.session_state["clf_report"] = report
                st.session_state["clf"] = clf
            except Exception as e:
                st.error(f"Training failed: {e}")

        if "clf" in st.session_state:
            with st.spinner("Loading scene for classification…"):
                try:
                    scenes = search_scenes(bbox=bbox, date_start=str(date_start),
                                           date_end=str(date_end), max_cloud_cover=cloud_max, max_items=1)
                    if scenes:
                        ds = load_bands(scenes[0], bands=["blue", "green", "red", "nir", "swir16", "swir22"],
                                        bbox=bbox, resolution=60)
                        clf = st.session_state["clf"]
                        label_map, prob_map = clf.predict_scene(ds)
                        st.session_state["label_map"] = label_map
                        st.session_state["prob_map"] = prob_map
                        st.session_state["class_names"] = clf.class_names()
                except Exception as e:
                    st.warning(f"Classification failed: {e}")

    if "clf_report" in st.session_state:
        report = st.session_state["clf_report"]
        acc = report.get("accuracy", 0)
        st.metric("Overall Accuracy", f"{acc:.2%}")
        df_report = pd.DataFrame({k: v for k, v in report.items()
                                   if isinstance(v, dict)}).T.reset_index()
        df_report.columns = ["Class"] + list(df_report.columns[1:])
        st.dataframe(df_report[["Class", "precision", "recall", "f1-score"]].round(3),
                     use_container_width=True)

    if "label_map" in st.session_state:
        label_map = st.session_state["label_map"]
        class_names = st.session_state.get("class_names", [])
        fig = go.Figure(go.Heatmap(
            z=label_map,
            colorscale=px.colors.qualitative.Bold[:len(class_names)],
            colorbar=dict(title="Class"),
        ))
        fig.update_layout(title="Predicted Land Cover", height=400)
        st.plotly_chart(fig, use_container_width=True)

        unique, counts = np.unique(label_map[label_map >= 0], return_counts=True)
        area_df = pd.DataFrame({
            "Class": [class_names[i] if i < len(class_names) else str(i) for i in unique],
            "Pixels": counts,
            "Area (km²)": counts * 0.0036,  # 60m pixels
        })
        fig2 = px.pie(area_df, values="Pixels", names="Class", title="Land Cover Distribution")
        st.plotly_chart(fig2, use_container_width=True)


# ============================================================
elif page == "Database":
    st.title("🗄️ Analysis Database")
    st.markdown("DuckDB records of all analyses and change events.")

    tab1, tab2 = st.tabs(["Analyses", "Change Events"])
    with tab1:
        df = query_analyses(limit=50)
        if not df.empty:
            st.dataframe(df[["id", "scene_id", "analysis_type", "created_at"]], use_container_width=True)
        else:
            st.info("No analyses stored yet. Run an analysis first.")
    with tab2:
        df = query_change_events(limit=50)
        if not df.empty:
            st.dataframe(df, use_container_width=True)
            fig = px.bar(df, x="date_start", y="mean_change", color="severity",
                         title="Change Events Over Time",
                         color_discrete_map={"critical": "red", "high": "orange",
                                             "moderate": "yellow", "low": "green", "minimal": "gray"})
            st.plotly_chart(fig, use_container_width=True)
        else:
            st.info("No change events stored yet.")
