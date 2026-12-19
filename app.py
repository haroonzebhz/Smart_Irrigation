"""
AquaRoof AI — Smart Rooftop Drip Irrigation (Phase 1 software prototype)

Run:
    pip install -r requirements.txt
    streamlit run app.py

Optional Groq secret:
    Create .streamlit/secrets.toml with:
    GROQ_API_KEY = "your-key"
    GROQ_MODEL = "openai/gpt-oss-20b"

All sensor readings are simulated or manually entered. No hardware is controlled.
"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import plotly.express as px
import streamlit as st

try:
    from groq import Groq
except ImportError:
    Groq = None

APP_DIR = Path(__file__).resolve().parent
DB_PATH = APP_DIR / "aquaroof.db"

st.set_page_config(
    page_title="AquaRoof AI | Smart Irrigation",
    page_icon="🌱",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ----------------------------- Visual identity -----------------------------
st.markdown(
    """
    /* Improve visibility of main page text */
section.main .stMarkdown,
section.main .stMarkdown p,
section.main .stMarkdown h2,
section.main .stMarkdown h3 {
    color: #173b2d !important;
}

/* Improve form labels and captions */
section.main label,
section.main [data-testid="stWidgetLabel"] p,
section.main [data-testid="stCaptionContainer"] {
    color: #234b38 !important;
    font-weight: 600;
}

/* Keep hero banner text white */
section.main .hero h1 {
    color: #ffffff !important;
}

section.main .hero p {
    color: #e2f6eb !important;
}

/* Improve crop form appearance */
section.main [data-testid="stForm"] {
    background: rgba(255, 255, 255, 0.9);
    border: 1px solid #d5e7dc;
    border-radius: 16px;
    padding: 20px;
}
    <style>
    @import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=Manrope:wght@600;700;800&display=swap');
    html, body, [class*="css"] {font-family:'DM Sans',sans-serif;}
    .stApp {background:linear-gradient(145deg,#f5fbf6 0%,#edf7f1 48%,#f8fbf8 100%);}
    h1,h2,h3 {font-family:'Manrope',sans-serif;color:#153d2c;}
    .hero {padding:1.45rem 1.7rem;border-radius:22px;color:white;
      background:linear-gradient(115deg,#123d2c 0%,#167451 58%,#28a477 100%);
      box-shadow:0 12px 35px rgba(20,90,60,.15);margin-bottom:1rem;}
    .hero h1 {color:white;margin:0;font-size:2.15rem;}
    .hero p {color:#d9f5e6;margin:.35rem 0 0 0;}
    .metric-card {background:white;border:1px solid #e1eee5;border-radius:16px;
      padding:16px 18px;box-shadow:0 5px 18px rgba(26,75,48,.05);min-height:112px;}
    .metric-label {font-size:.83rem;color:#61776a;font-weight:600;}
    .metric-value {font-family:'Manrope';font-size:1.8rem;font-weight:800;color:#174b34;margin-top:4px;}
    .metric-note {font-size:.76rem;color:#84958a;margin-top:2px;}
    .small-note {color:#718477;font-size:.82rem;}
    div[data-testid="stSidebar"] {background:#123d2c;}
    div[data-testid="stSidebar"] * {color:#f1fff5;}
    div[data-testid="stSidebar"] [data-testid="stRadio"] label {color:#f1fff5;}
    .stButton>button {border-radius:10px;font-weight:700;border:0;}
    .stButton>button[kind="primary"] {background:#167451;}
    </style>
    """,
    unsafe_allow_html=True,
)

# ----------------------------- Database ------------------------------------
def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with get_conn() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS crops (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                crop TEXT NOT NULL, area REAL NOT NULL, plants INTEGER NOT NULL,
                soil TEXT NOT NULL, stage TEXT NOT NULL,
                created_at TEXT NOT NULL
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS irrigation_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                log_date TEXT NOT NULL, crop TEXT NOT NULL,
                litres REAL NOT NULL, source TEXT NOT NULL
            )"""
        )
        conn.commit()


def load_crops() -> pd.DataFrame:
    with get_conn() as conn:
        return pd.read_sql_query("SELECT * FROM crops ORDER BY id DESC", conn)


def add_crop(crop: str, area: float, plants: int, soil: str, stage: str) -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO crops(crop,area,plants,soil,stage,created_at) VALUES(?,?,?,?,?,?)",
            (crop, area, plants, soil, stage, datetime.now().isoformat(timespec="seconds")),
        )
        conn.commit()


def delete_crop(crop_id: int) -> None:
    with get_conn() as conn:
        conn.execute("DELETE FROM crops WHERE id=?", (crop_id,))
        conn.commit()


def add_log(crop: str, litres: float, source: str = "Prototype recommendation") -> None:
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO irrigation_log(log_date,crop,litres,source) VALUES(?,?,?,?)",
            (date.today().isoformat(), crop, float(litres), source),
        )
        conn.commit()


def load_logs() -> pd.DataFrame:
    with get_conn() as conn:
        return pd.read_sql_query("SELECT * FROM irrigation_log ORDER BY log_date", conn)


init_db()

# ----------------------------- Crop model ----------------------------------
# These are illustrative prototype coefficients, NOT agronomic prescriptions.
CROP_DATA = {
    "Tomato": {"litres_m2": 3.0, "moisture_target": 55},
    "Spinach": {"litres_m2": 2.5, "moisture_target": 60},
    "Coriander": {"litres_m2": 2.0, "moisture_target": 55},
    "Lettuce": {"litres_m2": 2.5, "moisture_target": 60},
    "Chilli": {"litres_m2": 2.5, "moisture_target": 50},
    "Cucumber": {"litres_m2": 3.2, "moisture_target": 55},
    "Capsicum": {"litres_m2": 2.8, "moisture_target": 55},
    "Eggplant": {"litres_m2": 2.8, "moisture_target": 50},
}
STAGE_FACTOR = {"Seedling": 0.65, "Vegetative": 1.0, "Flowering/Fruiting": 1.15, "Mature": 0.85}
SOIL_FACTOR = {"Sandy": 1.15, "Loamy": 1.0, "Clay": 0.85, "Potting mix": 1.0}


def irrigation_advice(
    crop: str, area: float, moisture: float, temp: float, humidity: float,
    rainfall: float, stage: str, soil: str, water_available: bool,
) -> dict[str, Any]:
    """Transparent demo heuristic. Values need local agronomic calibration."""
    base = CROP_DATA[crop]
    target = base["moisture_target"]
    # Temperature/humidity modifiers are deliberately bounded.
    weather_factor = float(np.clip(1 + (temp - 25) * 0.012 - (humidity - 55) * 0.003, 0.75, 1.25))
    stage_factor = STAGE_FACTOR[stage]
    soil_factor = SOIL_FACTOR[soil]
    rainfall_factor = 0.65 if rainfall >= 8 else (0.85 if rainfall >= 3 else 1.0)
    estimated_litres = area * base["litres_m2"] * stage_factor * soil_factor * weather_factor * rainfall_factor
    estimated_litres = round(max(0.0, estimated_litres), 1)

    if moisture >= target + 8:
        status, reason, litres = "Not required", "Soil moisture is already above the illustrative crop target.", 0.0
    elif moisture >= target:
        status, reason, litres = "Monitor", "Moisture is near or slightly above the illustrative target. Recheck before watering.", 0.0
    elif rainfall >= 8 and moisture >= target - 10:
        status, reason, litres = "Monitor", "Recent/forecast rainfall may contribute water; check the container soil before irrigating.", 0.0
    elif not water_available:
        status, reason, litres = "Water unavailable", "Water availability is marked as insufficient. Prioritise critical plants and check for leaks.", 0.0
    else:
        status, reason, litres = "Irrigation required", "Moisture is below the illustrative target; a small, measured irrigation may be appropriate.", estimated_litres

    # Demonstration duration assumes a notional 2 L/hour emitter per plant.
    emitters = max(1, int(round(area * 4)))
    flow_lph = emitters * 2.0
    duration = round((litres / flow_lph) * 60, 1) if litres > 0 else 0.0
    tips = [
        "Water near the root zone rather than wetting the whole rooftop.",
        "Check drainage and avoid standing water in containers.",
        "Recheck soil moisture before repeating irrigation.",
    ]
    if temp >= 32:
        tips.append("Hot conditions can increase water loss; inspect plants during the hottest days.")
    if rainfall >= 3:
        tips.append("Account for rainfall and verify container moisture before adding water.")
    return {
        "status": status, "reason": reason, "litres": litres,
        "duration_min": duration, "target": target, "tips": tips,
        "weather_factor": round(weather_factor, 2),
        "assumptions": f"{emitters} notional emitters at 2 L/hour each; prototype crop coefficient {base['litres_m2']} L/m²/day.",
    }


# ----------------------------- AI helper -----------------------------------
def get_secret(name: str, default: str = "") -> str:
    try:
        return str(st.secrets.get(name, default))
    except Exception:
        return os.getenv(name, default)


def ask_groq(question: str, context: str) -> str:
    api_key = get_secret("GROQ_API_KEY")
    model = get_secret("GROQ_MODEL", "openai/gpt-oss-20b")
    if not api_key:
        raise RuntimeError("No Groq API key configured. You can still use the rule-based irrigation engine.")
    if Groq is None:
        raise RuntimeError("Groq package is not installed. Install requirements.txt and restart.")
    client = Groq(api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are AquaRoof AI, a cautious rooftop vegetable gardening assistant. "
                    "Use plain language. Treat supplied sensor readings as simulated unless stated otherwise. "
                    "Do not claim certainty about plant diseases or exact agronomic needs. "
                    "Explain that recommendations are estimates and encourage checking actual soil and local advice. "
                    "Never claim to control pumps, valves, or hardware."
                ),
            },
            {"role": "user", "content": f"Garden context: {context}\n\nQuestion: {question}"},
        ],
        temperature=0.4,
        max_tokens=700,
    )
    return response.choices[0].message.content or "I could not generate a response."


def metric_card(label: str, value: str, note: str, emoji: str) -> None:
    st.markdown(
        f"""<div class="metric-card"><div class="metric-label">{emoji} &nbsp;{label}</div>
        <div class="metric-value">{value}</div><div class="metric-note">{note}</div></div>""",
        unsafe_allow_html=True,
    )


# ----------------------------- Sidebar -------------------------------------
with st.sidebar:
    st.markdown("## 🌱 AquaRoof AI")
    st.caption("SMART ROOFTOP GARDENING")
    page = st.radio(
        "NAVIGATION",
        ["Overview", "Crop Garden", "Irrigation Lab", "Water Analytics", "AI Garden Assistant", "About & Setup"],
        label_visibility="visible",
    )
    st.divider()
    st.caption("PHASE 1 · SOFTWARE SIMULATION")
    st.info("No physical sensors, pumps, or valves are connected in this prototype.")

crops_df = load_crops()
logs_df = load_logs()

# ----------------------------- Hero ----------------------------------------
st.markdown(
    '<div class="hero"><h1>🌿 Grow smarter with every drop.</h1>'
    '<p>AI-assisted rooftop vegetable irrigation · Designed for accessible, water-conscious gardening</p></div>',
    unsafe_allow_html=True,
)

# ----------------------------- Overview ------------------------------------
if page == "Overview":
    st.subheader("Garden at a glance")
    total_area = float(crops_df["area"].sum()) if not crops_df.empty else 0.0
    crop_count = len(crops_df)
    simulated_moisture = float(st.session_state.get("moisture", 42))
    daily_estimate = 0.0
    if not crops_df.empty:
        for _, row in crops_df.iterrows():
            daily_estimate += row["area"] * CROP_DATA.get(row["crop"], CROP_DATA["Tomato"])["litres_m2"] * STAGE_FACTOR.get(row["stage"], 1)
    weekly_usage = float(logs_df.tail(7)["litres"].sum()) if not logs_df.empty else 0.0

    cols = st.columns(4)
    with cols[0]: metric_card("Garden area", f"{total_area:.1f} m²", "Sum of registered crop areas", "📐")
    with cols[1]: metric_card("Crop entries", str(crop_count), "Registered garden beds/containers", "🥬")
    with cols[2]: metric_card("Illustrative daily need", f"{daily_estimate:.1f} L", "Estimate before live soil/weather adjustment", "💧")
    with cols[3]: metric_card("Logged water · 7 days", f"{weekly_usage:.1f} L", "Based on saved irrigation logs", "📊")

    left, right = st.columns([1.35, 1])
    with left:
        st.markdown("### Your garden")
        if crops_df.empty:
            st.info("Your garden is empty. Open **Crop Garden** to add your first vegetable.")
        else:
            view = crops_df[["crop", "area", "plants", "soil", "stage"]].rename(
                columns={"crop": "Vegetable", "area": "Area (m²)", "plants": "Plants", "soil": "Soil", "stage": "Growth stage"}
            )
            st.dataframe(view, use_container_width=True, hide_index=True)
    with right:
        st.markdown("### Demo environment")
        st.metric("Soil moisture", f"{simulated_moisture:.0f}%", "Simulated value")
        st.progress(min(1.0, max(0.0, simulated_moisture / 100)))
        st.caption("Use Irrigation Lab to change simulated sensor readings.")
        st.markdown("**Quick actions**")
        if st.button("＋ Add a vegetable", use_container_width=True):
            st.session_state["nav_target"] = "Crop Garden"
            st.info("Choose Crop Garden from the navigation menu.")

    st.markdown("### How AquaRoof works")
    c1, c2, c3 = st.columns(3)
    with c1:
        st.markdown("**1 · Observe**")
        st.write("Enter crop, soil, weather, and simulated moisture information.")
    with c2:
        st.markdown("**2 · Analyse**")
        st.write("A transparent rule-based engine estimates whether irrigation may be needed.")
    with c3:
        st.markdown("**3 · Learn**")
        st.write("Review water logs and ask the AI assistant to explain gardening concepts.")

# ----------------------------- Crop Garden ---------------------------------
elif page == "Crop Garden":
    st.subheader("🥗 Crop & rooftop garden management")
    st.write("Add the vegetables you grow. Each entry represents a crop bed or container group.")
    with st.form("add_crop_form", clear_on_submit=True):
        a, b = st.columns(2)
        with a:
            crop_name = st.selectbox("Vegetable", list(CROP_DATA.keys()))
            area = st.number_input("Growing area (m²)", min_value=0.1, max_value=500.0, value=1.0, step=0.1)
            plants = st.number_input("Approximate number of plants", min_value=1, max_value=10000, value=4, step=1)
        with b:
            soil = st.selectbox("Soil / growing medium", list(SOIL_FACTOR.keys()))
            stage = st.selectbox("Growth stage", list(STAGE_FACTOR.keys()))
            st.caption("Tip: measure the actual growing surface, not the entire roof.")
        submitted = st.form_submit_button("＋ Save crop", type="primary", use_container_width=True)
        if submitted:
            add_crop(crop_name, float(area), int(plants), soil, stage)
            st.success(f"{crop_name} added to your garden.")
            st.rerun()

    st.markdown("### Registered crops")
    crops_df = load_crops()
    if crops_df.empty:
        st.info("No crops yet. Add one using the form above.")
    else:
        display = crops_df[["id", "crop", "area", "plants", "soil", "stage", "created_at"]].rename(
            columns={"id": "ID", "crop": "Vegetable", "area": "Area (m²)", "plants": "Plants", "soil": "Soil", "stage": "Stage", "created_at": "Added"}
        )
        st.dataframe(display, use_container_width=True, hide_index=True)
        ids = crops_df["id"].astype(int).tolist()
        selected_id = st.selectbox("Select an entry to remove", ids, format_func=lambda x: f"Entry #{x} — {crops_df.loc[crops_df.id == x, 'crop'].iloc[0]}")
        if st.button("Remove selected crop", type="secondary"):
            delete_crop(int(selected_id))
            st.success("Crop entry removed.")
            st.rerun()

# ----------------------------- Irrigation Lab ------------------------------
elif page == "Irrigation Lab":
    st.subheader("💧 Irrigation decision lab")
    st.warning("Prototype only: all readings are simulated or manually entered. This tool does not operate irrigation hardware.")
    if crops_df.empty:
        st.info("Add at least one vegetable in Crop Garden to use the recommendation engine.")
    else:
        selected = st.selectbox(
            "Choose a crop entry",
            crops_df["id"].astype(int).tolist(),
            format_func=lambda x: f"{crops_df.loc[crops_df.id == x, 'crop'].iloc[0]} · {crops_df.loc[crops_df.id == x, 'area'].iloc[0]} m² · #{x}",
        )
        crop_row = crops_df.loc[crops_df.id == selected].iloc[0]
        st.markdown(f"**Selected:** {crop_row['crop']} · {crop_row['area']} m² · {crop_row['plants']} plants")
        st.markdown("#### Environmental and soil inputs")
        x1, x2, x3 = st.columns(3)
        with x1:
            moisture = st.slider("Soil moisture (%)", 0, 100, int(st.session_state.get("moisture", 42)), help="Illustrative reading. Actual sensor calibration varies by soil.")
            temp = st.slider("Temperature (°C)", -5, 50, 30)
        with x2:
            humidity = st.slider("Relative humidity (%)", 0, 100, 55)
            rainfall = st.number_input("Rainfall estimate (mm)", 0.0, 100.0, 0.0, 1.0)
        with x3:
            water_available = st.toggle("Water is available", value=True)
            st.caption("A real sensor may later provide these readings automatically.")
        st.session_state["moisture"] = moisture
        if st.button("Analyse irrigation need", type="primary", use_container_width=True):
            result = irrigation_advice(
                crop_row["crop"], float(crop_row["area"]), moisture, temp, humidity,
                rainfall, crop_row["stage"], crop_row["soil"], water_available,
            )
            st.session_state["last_result"] = result
            st.session_state["last_crop"] = str(crop_row["crop"])
        result = st.session_state.get("last_result")
        if result:
            st.markdown("---")
            st.markdown("### Recommendation")
            status = result["status"]
            if status == "Irrigation required":
                st.success(f"**{status}**")
            elif status == "Water unavailable":
                st.error(f"**{status}**")
            else:
                st.info(f"**{status}**")
            st.write(result["reason"])
            m1, m2, m3 = st.columns(3)
            with m1: metric_card("Estimated water", f"{result['litres']:.1f} L", "Illustrative daily quantity", "🚿")
            with m2: metric_card("Estimated run time", f"{result['duration_min']:.1f} min", "Assumes 2 L/hour per notional emitter", "⏱️")
            with m3: metric_card("Moisture target", f"{result['target']}%", "Prototype reference only", "🌱")
            st.markdown("**Water-wise suggestions**")
            for tip in result["tips"]:
                st.write("• " + tip)
            st.caption("Calculation assumptions: " + result["assumptions"])
            st.caption("These coefficients are demonstration assumptions, not validated crop-specific prescriptions. Calibrate with local agricultural guidance and real measurements.")
            if result["litres"] > 0 and st.button("Save this estimate to water log"):
                add_log(str(crop_row["crop"]), float(result["litres"]))
                st.success("Estimate saved to your log. This does not mean water was physically delivered.")

# ----------------------------- Analytics -----------------------------------
elif page == "Water Analytics":
    st.subheader("📈 Water usage & garden analytics")
    logs_df = load_logs()
    if logs_df.empty:
        st.info("No water estimates have been logged yet. Run an analysis in Irrigation Lab and save an estimate.")
    else:
        logs_df["log_date"] = pd.to_datetime(logs_df["log_date"])
        total = float(logs_df["litres"].sum())
        avg = float(logs_df.groupby("log_date")["litres"].sum().mean())
        a, b, c = st.columns(3)
        with a: metric_card("Logged estimate", f"{total:.1f} L", "Sum of saved recommendation estimates", "💧")
        with b: metric_card("Average per active day", f"{avg:.1f} L", "Only dates with saved logs", "📅")
        with c: metric_card("Saved entries", str(len(logs_df)), "Estimates, not flow-meter readings", "🧾")
        daily = logs_df.groupby("log_date", as_index=False)["litres"].sum()
        fig = px.bar(daily, x="log_date", y="litres", title="Saved estimated irrigation volume by date",
                     labels={"log_date": "Date", "litres": "Estimated litres"})
        fig.update_layout(plotly_white=True, margin=dict(l=10, r=10, t=55, b=10))
        st.plotly_chart(fig, use_container_width=True)
        by_crop = logs_df.groupby("crop", as_index=False)["litres"].sum()
        fig2 = px.pie(by_crop, names="crop", values="litres", hole=0.55, title="Share of logged estimates by crop")
        st.plotly_chart(fig2, use_container_width=True)
        st.markdown("### About water-saving estimates")
        st.info("A trustworthy water-saving comparison needs a measured baseline (for example, a recorded conventional watering volume) and measured drip-system flow. This software-only prototype does not claim a percentage saving because no real baseline or flow meter is connected.")
        st.dataframe(logs_df.rename(columns={"log_date": "Date", "crop": "Crop", "litres": "Estimated litres", "source": "Record type"}), use_container_width=True, hide_index=True)

# ----------------------------- AI Assistant --------------------------------
elif page == "AI Garden Assistant":
    st.subheader("🤖 Ask AquaRoof AI")
    st.write("Ask about rooftop vegetables, soil moisture, watering practices, or how to understand your prototype recommendation.")
    st.caption("AI responses are educational suggestions, not a substitute for local agricultural advice.")
    context = "No crops registered."
    if not crops_df.empty:
        context = crops_df[["crop", "area", "soil", "stage"]].to_dict(orient="records").__str__()
    last = st.session_state.get("last_result")
    if last:
        context += f"\nLast rule-based result: {last}"
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    for msg in st.session_state.chat_history:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
    question = st.chat_input("For example: How should I water tomatoes in hot weather?")
    if question:
        st.session_state.chat_history.append({"role": "user", "content": question})
        with st.chat_message("user"):
            st.markdown(question)
        with st.chat_message("assistant"):
            try:
                answer = ask_groq(question, context)
                st.markdown(answer)
            except Exception as exc:
                answer = (
                    "I cannot reach the Groq AI service right now. The core irrigation calculator still works "
                    "in the Irrigation Lab. Check your API key, selected model access, internet connection, "
                    f"and account limits. Technical detail: {exc}"
                )
                st.warning(answer)
        st.session_state.chat_history.append({"role": "assistant", "content": answer})
    if st.button("Clear conversation"):
        st.session_state.chat_history = []
        st.rerun()

# ----------------------------- About / setup -------------------------------
elif page == "About & Setup":
    st.subheader("🌍 About AquaRoof AI")
    st.write(
        "AquaRoof AI is a software-first prototype for helping rooftop vegetable growers "
        "understand irrigation needs through crop records, transparent rules, simulated readings, "
        "water-use logs, and an optional AI assistant."
    )
    st.markdown("### What works in this Phase 1 prototype?")
    for item in [
        "Crop registration and deletion, stored in a local SQLite database.",
        "Rule-based irrigation status and illustrative water/time estimates.",
        "Manual and simulated soil/environment readings.",
        "Water-use estimate history and interactive charts.",
        "Optional Groq chatbot with graceful fallback when the API is unavailable.",
    ]:
        st.write("✅ " + item)
    st.markdown("### What does not work yet?")
    for item in [
        "No live soil or weather sensors are connected.",
        "No pump, valve, or physical drip line is controlled.",
        "No verified water-saving percentage is calculated.",
        "Crop coefficients and moisture thresholds require local agronomic validation.",
    ]:
        st.write("• " + item)
    st.markdown("### Configure Groq (optional)")
    st.code(
        'GROQ_API_KEY = "paste-your-key-here"\nGROQ_MODEL = "openai/gpt-oss-20b"',
        language="toml",
    )
    st.caption("Save this as .streamlit/secrets.toml in your project folder. Do not upload this file or your key to GitHub.")
    st.markdown("### Future hardware data contract")
    st.code(
        '{\n  "device_id": "aquaroof-bed-01",\n  "timestamp": "2026-12-19T10:30:00Z",\n  "soil_moisture_pct": 42.5,\n  "temperature_c": 29.0,\n  "humidity_pct": 58.0,\n  "flow_lpm": 0.0\n}',
        language="json",
    )
    st.write("A future ESP32 can send a payload like this to a secured HTTP or MQTT service. The app should validate device identity, units, timestamps, and sensor calibration before using live readings.")
    st.markdown("### Data location")
    st.code(str(DB_PATH), language="text")
    st.caption("Local SQLite storage is suitable for a single-instance demo. For multi-user deployment, use a hosted database and authentication.")

st.markdown("---")
st.markdown(
    '<div style="text-align:center;color:#789184;font-size:.8rem;">AquaRoof AI · Phase 1 prototype · '
    'Simulated data only · Built for learning and hackathon demonstration</div>',
    unsafe_allow_html=True,
)
