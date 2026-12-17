import io
import json
import math
from decimal import Decimal, ROUND_HALF_UP
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

st.set_page_config(page_title="Career Venture Lab — ROB-3 (AP Calculus)", layout="wide")

# Embedded fixture CSV so app.py works standalone on GitHub/Streamlit Cloud
EMBEDDED_MONTHLY_FIXTURE_CSV = """month,requested,capacity_override,ad_cost
2027-01,40,30,0
2027-02,44,30,100
2027-03,36,22,0
"""

# --- Constants & Defaults (ROB-3 Handbook Specification) ---
DEFAULT_STATE = {
    "team_id": "ROB-CALC-A",
    "course": "AP Calculus",
    "pathway_id": "ROB-3",
    "selected_level": "Advanced",
    "snapshot_id": "SNAP-ROB3-001",
    "state_version": 1,
    "simulation_date": "2027-01-31",
    "base_period": "monthly",
    "base_price": 120.0,
    "D0": 40,
    "staff_hours": 90.0,
    "hours_per_unit": 3.0,
    "opening_cash": 5000.0,
    "equipment_assets": 4000.0,
    "owner_equity": 12000.0,
    "retained_earnings": 0.0,
    "opening_stock_units": 100,
    "component_unit_cost": 30.0,
    "restock_units": 0,
    "defect_rate": 0.0,
    "var_components": 30.0,
    "var_assembly": 20.0,
    "var_packaging": 10.0,
    "var_warranty": 5.0,
    "fixed_workspace": 250.0,
    "fixed_software": 100.0,
    "fixed_maintenance": 150.0,
    "fixed_admin": 100.0,
    "ad_cost": 0.0,
    "ledger": [],
    "processed_run_ids": [],
    "campaigns": [],
    "launched_campaign_ids": [],
    "decisions": [],
    "cross_course": [
        {
            "subject": "Engineering / Robotics",
            "concept": "Sensor Testing & Defect Rates",
            "business_use": "Quantify how failed kit builds consume component inventory and labor while producing zero revenue, affecting safety and customer trust.",
            "artifact": "Defect-rate sensitivity test & QA log",
            "complexity": "Apply and compare",
        },
        {
            "subject": "Computer Science",
            "concept": "State Integrity & Duplicate-Run Protection",
            "business_use": "Prevent stale snapshots, wrong team_id imports, and duplicate campaign launches from corrupting the inventory and cash ledger.",
            "artifact": "Pytest acceptance suite & Snapshot JSON validation",
            "complexity": "Apply and compare",
        },
    ],
}

def money(val: float) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def compute_rob_month(
    requested: int,
    base_price: float,
    staff_hours: float,
    hours_per_unit: float,
    opening_stock_units: int,
    restock_units: int,
    component_unit_cost: float,
    defect_rate: float,
    noncomp_var_per_unit: float,
    fixed_total: float,
    ad_cost: float,
    opening_cash: float,
    capacity_override: int | None = None,
) -> dict:
    if (
        requested < 0 or base_price < 0 or staff_hours < 0 or hours_per_unit <= 0
        or opening_stock_units < 0 or restock_units < 0 or component_unit_cost < 0
    ):
        raise ValueError("Inputs must be nonnegative (and hours_per_unit > 0).")
    if not (0.0 <= defect_rate <= 1.0):
        raise ValueError("defect_rate must be in [0, 1].")

    derived_cap = math.floor(staff_hours / hours_per_unit)
    cap = int(capacity_override) if capacity_override is not None else derived_cap

    available_stock = int(opening_stock_units) + int(restock_units)
    attempted = min(int(requested), cap, available_stock)
    failed = math.floor(attempted * defect_rate)
    sold = attempted - failed
    unserved = max(0, int(requested) - attempted)

    rev = money(base_price * sold)
    comp_consumed = money(attempted * component_unit_cost)
    noncomp_cash = money(attempted * noncomp_var_per_unit)
    var_exp = comp_consumed + noncomp_cash
    fix_exp = money(fixed_total)
    ad_exp = money(ad_cost)
    total_exp = var_exp + fix_exp + ad_exp
    profit = rev - total_exp

    restock_cash = money(restock_units * component_unit_cost)
    closing_cash = money(opening_cash) + rev - noncomp_cash - fix_exp - ad_exp - restock_cash
    ending_stock_units = available_stock - attempted
    ending_inventory_val = money(ending_stock_units * component_unit_cost)

    return {
        "derived_capacity": derived_cap,
        "effective_capacity": cap,
        "requested": int(requested),
        "attempted": attempted,
        "failed": failed,
        "sold": sold,
        "unserved": unserved,
        "ending_stock_units": ending_stock_units,
        "ending_inventory_val": float(ending_inventory_val),
        "revenue": float(rev),
        "variable_expense": float(var_exp),
        "fixed_expense": float(fix_exp),
        "ad_cost": float(ad_exp),
        "total_expense": float(total_exp),
        "profit": float(profit),
        "restock_cash": float(restock_cash),
        "closing_cash": float(closing_cash),
    }

def ap_calc_profit_and_deriv(p: float, a: float, b: float, v: float, F: float, cap: int):
    q = max(0.0, a - b * p)
    corner_p = (a - cap) / b if b > 0 else 0.0
    if q > cap:
        s = cap
        prof = (p - v) * s - F
        dprof = float(cap)
        branch = "capacity"
    else:
        s = q
        prof = (p - v) * s - F
        dprof = (a + b * v - 2 * b * p) if q > 0 else 0.0
        branch = "demand" if q > 0 else "zero"
    return s, prof, dprof, branch, corner_p

def rate_integration_exercise():
    # r(t) = 100 + 20t, c(t) = 60 + 5t on [0, 10]
    rev = 100 * 10 + 10 * (10 ** 2)   # 2000
    cost = 60 * 10 + 2.5 * (10 ** 2)  # 850
    return rev, cost, rev - cost

if "state" not in st.session_state:
    st.session_state.state = json.loads(json.dumps(DEFAULT_STATE))

state = st.session_state.state
noncomp_var = state["var_assembly"] + state["var_packaging"] + state["var_warranty"]
var_unit = state["component_unit_cost"] + noncomp_var
fixed_tot = state["fixed_workspace"] + state["fixed_software"] + state["fixed_maintenance"] + state["fixed_admin"]

# --- Sidebar: Snapshot & Save/Load ---
st.sidebar.title("ROB-3 Control Panel")
st.sidebar.caption(f"Team: **{state['team_id']}** | Version: **v{state['state_version']}**")
state["selected_level"] = st.sidebar.selectbox(
    "AP Calculus Challenge Level",
    ["Foundation", "Applied", "Advanced"],
    index=["Foundation", "Applied", "Advanced"].index(state["selected_level"]),
)
st.sidebar.divider()
st.sidebar.subheader("Save / Load Snapshot JSON")
snapshot_json = json.dumps(state, indent=2)
st.sidebar.download_button(
    "Download Snapshot JSON",
    data=snapshot_json,
    file_name=f"{state['team_id']}_v{state['state_version']}.json",
    mime="application/json",
)
uploaded = st.sidebar.file_uploader("Import Snapshot JSON", type=["json"])
if uploaded is not None:
    try:
        incoming = json.load(uploaded)
        if incoming.get("team_id") != state["team_id"]:
            st.sidebar.error(f"Rejected: Wrong team_id ({incoming.get('team_id')}). Expected {state['team_id']}.")
        elif incoming.get("state_version", 0) < state["state_version"]:
            st.sidebar.error(f"Rejected: Stale version (v{incoming.get('state_version')}) < current v{state['state_version']}.")
        else:
            st.session_state.state = incoming
            st.sidebar.success("Snapshot imported and verified!")
            st.rerun()
    except Exception as e:
        st.sidebar.error(f"Invalid JSON: {e}")

if st.sidebar.button("Reset to ROB-3 Defaults"):
    st.session_state.state = json.loads(json.dumps(DEFAULT_STATE))
    st.rerun()

# --- Main Tabs (Stages 1, 2 & 3) ---
st.title("Career Venture Lab — ROB-3: Robotics Kit & Repair Studio")
st.caption("Stages 1–3 Complete | Course: AP Calculus | Fictional simulation only")

tabs = st.tabs([
    "Overview & Inputs",
    "Math Skills (AP Calculus)",
    "Operations & Ledger",
    "Report Center",
    "Marketing Studio",
    "Practice Quizzes",
    "Cross-Course Connections",
    "Fixture Tests",
])

# --- Tab 1: Overview & Inputs ---
with tabs[0]:
    col1, col2, col3 = st.columns(3)
    with col1:
        st.subheader("Core Inputs")
        state["base_price"] = st.number_input("Base Price ($/kit)", min_value=1.0, value=float(state["base_price"]), step=5.0)
        state["D0"] = st.number_input("Baseline Demand D0 (kits/mo)", min_value=0, value=int(state["D0"]), step=1)
        state["staff_hours"] = st.number_input("Staff Hours / month", min_value=0.0, value=float(state["staff_hours"]), step=3.0)
        state["hours_per_unit"] = st.number_input("Hours per Kit", min_value=0.5, value=float(state["hours_per_unit"]), step=0.5)
    with col2:
        st.subheader("Inventory & Quality")
        state["opening_stock_units"] = st.number_input("Opening Stock (component sets)", min_value=0, value=int(state["opening_stock_units"]), step=5)
        state["restock_units"] = st.number_input("Restock Units Purchased", min_value=0, value=int(state["restock_units"]), step=5)
        state["defect_rate"] = st.slider("Defect Rate (failed builds)", 0.0, 1.0, float(state["defect_rate"]), 0.05)
        state["ad_cost"] = st.number_input("Own Advertising Cost ($/mo)", min_value=0.0, value=float(state["ad_cost"]), step=10.0)
    with col3:
        st.subheader("Opening Balances & Costs")
        state["opening_cash"] = st.number_input("Opening Cash ($)", min_value=0.0, value=float(state["opening_cash"]), step=100.0)
        st.metric("Variable Cost / Attempted Kit", f"${var_unit:.2f}")
        st.metric("Fixed Cost / Month", f"${fixed_tot:.2f}")
        st.caption("Owner equity $12,000 | Equipment $4,000 | Opening inventory $3,000 | Cash $5,000")

    res = compute_rob_month(
        requested=state["D0"],
        base_price=state["base_price"],
        staff_hours=state["staff_hours"],
        hours_per_unit=state["hours_per_unit"],
        opening_stock_units=state["opening_stock_units"],
        restock_units=state["restock_units"],
        component_unit_cost=state["component_unit_cost"],
        defect_rate=state["defect_rate"],
        noncomp_var_per_unit=noncomp_var,
        fixed_total=fixed_tot,
        ad_cost=state["ad_cost"],
        opening_cash=state["opening_cash"],
    )
    st.divider()
    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("Capacity", f"{res['derived_capacity']} kits")
    m2.metric("Sold / Failed", f"{res['sold']} / {res['failed']}")
    m3.metric("Ending Stock", f"{res['ending_stock_units']} sets")
    m4.metric("Operating Profit", f"${res['profit']:,.2f}")
    m5.metric("Closing Cash", f"${res['closing_cash']:,.2f}")
    if res["closing_cash"] < 1000:
        st.warning("Finance alert: Closing cash is below $1,000!")

# --- Tab 2: AP Calculus Math Skills ---
with tabs[1]:
    st.subheader(f"AP Calculus Panel — Level: {state['selected_level']}")
    cap = res["derived_capacity"]
    p0, D0 = state["base_price"], state["D0"]
    a = 2 * D0
    b = D0 / p0 if p0 > 0 else 1.0
    crit_uncon = (a + b * var_unit) / (2 * b)
    corner_p = (a - cap) / b if b > 0 else 0.0

    prices = [i for i in range(0, int(2 * p0) + 1)]
    profs, dprofs = [], []
    for p in prices:
        _, pr, dp, _, _ = ap_calc_profit_and_deriv(p, a, b, var_unit, fixed_tot, cap)
        profs.append(pr)
        dprofs.append(dp)

    if state["selected_level"] == "Foundation":
        st.markdown(f"**Unconstrained:** $q(p) = {a} - {b:.5f}p$, $P(p) = (p - {var_unit:.0f})({a} - {b:.5f}p) - {fixed_tot:.0f}$")
        st.markdown(f"- Derivative: $P'(p) = a + bv - 2bp$ | Unconstrained critical point: **$p^* = ${crit_uncon:.2f}**")
        u_profs = [(p - var_unit) * (a - b * p) - fixed_tot for p in prices]
        u_dprofs = [a + b * var_unit - 2 * b * p for p in prices]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=prices, y=u_profs, mode="lines", name="Unconstrained P(p)"))
        fig.add_vline(x=crit_uncon, line_dash="dash", annotation_text=f"p*=${crit_uncon:.2f}")
        fig.update_layout(title="Unconstrained Profit P(p)", xaxis_title="Price ($)", yaxis_title="Profit ($/mo)")
        st.plotly_chart(fig, use_container_width=True)

        fig_d = go.Figure()
        fig_d.add_trace(go.Scatter(x=prices, y=u_dprofs, mode="lines", name="P'(p) ($/kit-dollar)"))
        fig_d.add_hline(y=0, line_dash="dot")
        fig_d.update_layout(title="Derivative P'(p)", xaxis_title="Price ($)", yaxis_title="$/$ price change")
        st.plotly_chart(fig_d, use_container_width=True)

    elif state["selected_level"] == "Applied":
        st.markdown(f"**Constrained Piecewise Model:** $s(p) = \min({cap}, \max(0, {a} - {b:.5f}p))$")
        st.markdown(f"- Capacity corner: **$p = ${corner_p:.2f}** ($P'(p)$ is **undefined** at the corner) | Unconstrained $p^* = ${crit_uncon:.2f}")
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=prices, y=profs, mode="lines", name="Constrained Profit P(p)"))
        fig.add_vline(x=corner_p, line_dash="dash", annotation_text=f"Corner p=${corner_p:.2f}")
        fig.add_hline(y=0, line_dash="dot")
        fig.update_layout(title="Capacity-Constrained Profit P(p)", xaxis_title="Price ($)", yaxis_title="Profit ($/mo)")
        st.plotly_chart(fig, use_container_width=True)

        fig_d = go.Figure()
        fig_d.add_trace(go.Scatter(x=prices, y=dprofs, mode="lines", name="Piecewise P'(p)"))
        fig_d.add_vline(x=corner_p, line_dash="dash", annotation_text="Undefined corner")
        fig_d.add_hline(y=0, line_dash="dot")
        fig_d.update_layout(title="Piecewise Derivative P'(p) (do not differentiate floor())", xaxis_title="Price ($)", yaxis_title="$/$ price change")
        st.plotly_chart(fig_d, use_container_width=True)

    else:
        rev_int, cost_int, prof_int = rate_integration_exercise()
        st.markdown("**Advanced — Time-Dependent Rate Integration (Isolated Campaign Exercise):**")
        st.markdown("$r(t) = 100 + 20t$ and $c(t) = 60 + 5t$ in $/day over $0 \le t \le 10$")
        c1, c2, c3 = st.columns(3)
        c1.metric("Accumulated Revenue", f"${rev_int:,.2f}")
        c2.metric("Accumulated Cost", f"${cost_int:,.2f}")
        c3.metric("Net Accumulated Profit", f"${prof_int:,.2f}")
        ts = list(range(0, 11))
        rs = [100 + 20 * t for t in ts]
        cs = [60 + 5 * t for t in ts]
        fig_i = go.Figure()
        fig_i.add_trace(go.Scatter(x=ts, y=rs, mode="lines+markers", name="r(t) Revenue Rate ($/day)", fill="tonexty"))
        fig_i.add_trace(go.Scatter(x=ts, y=cs, mode="lines+markers", name="c(t) Cost Rate ($/day)"))
        fig_i.update_layout(title="Rate Functions r(t) & c(t) over 10 Days", xaxis_title="Day (t)", yaxis_title="$ / day")
        st.plotly_chart(fig_i, use_container_width=True)
        st.caption("Note: This rate exercise models a 10-day campaign and does not replace the monthly ledger.")

# --- Tab 3: Operations & Ledger ---
with tabs[2]:
    st.subheader("Run Single Monthly Period into Ledger")
    run_id = st.text_input("Unique run_id", value=f"RUN-{state['simulation_date']}")
    if st.button("Approve & Post Month to Ledger"):
        if run_id in state["processed_run_ids"]:
            st.warning(f"Duplicate run_id '{run_id}' rejected. No new transaction recorded.")
        else:
            entry = {"run_id": run_id, "date": state["simulation_date"], **res}
            state["ledger"].append(entry)
            state["processed_run_ids"].append(run_id)
            state["opening_cash"] = res["closing_cash"]
            state["opening_stock_units"] = res["ending_stock_units"]
            state["restock_units"] = 0
            state["retained_earnings"] += res["profit"]
            state["state_version"] += 1
            st.success(f"Posted {run_id}. State advanced to v{state['state_version']}.")
    if state["ledger"]:
        df_led = pd.DataFrame(state["ledger"])
        st.dataframe(df_led, use_container_width=True)
        st.download_button("Export Ledger CSV", df_led.to_csv(index=False), "rob3_ledger.csv", "text/csv")
    else:
        st.info("No ledger transactions recorded yet.")

# --- Tab 4: Report Center (Stage 2) ---
with tabs[3]:
    st.subheader(f"Report Center — Projected Snapshot v{state['state_version']}")
    st.caption("Viewing reports does not create transactions or advance the simulation.")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Income Statement (Current Period)**")
        inc_df = pd.DataFrame([
            {"Line Item": "Sales Revenue", "Amount ($)": res["revenue"]},
            {"Line Item": "Variable Expense (attempted kits)", "Amount ($)": -res["variable_expense"]},
            {"Line Item": "Fixed Operating Expense", "Amount ($)": -res["fixed_expense"]},
            {"Line Item": "Own Marketing Expense", "Amount ($)": -res["ad_cost"]},
            {"Line Item": "Net Operating Profit", "Amount ($)": res["profit"]},
        ])
        st.dataframe(inc_df, use_container_width=True, hide_index=True)

    with c2:
        st.markdown("**Simplified Balance Sheet (Post-Period Projection)**")
        total_assets = res["closing_cash"] + state["equipment_assets"] + res["ending_inventory_val"]
        projected_re = state["retained_earnings"] + res["profit"]
        total_equity = state["owner_equity"] + projected_re
        bal_df = pd.DataFrame([
            {"Line Item": "Cash", "Amount ($)": res["closing_cash"]},
            {"Line Item": "Inventory (components)", "Amount ($)": res["ending_inventory_val"]},
            {"Line Item": "Equipment Assets", "Amount ($)": state["equipment_assets"]},
            {"Line Item": "Total Assets", "Amount ($)": total_assets},
            {"Line Item": "Owner Equity", "Amount ($)": state["owner_equity"]},
            {"Line Item": "Retained Earnings", "Amount ($)": projected_re},
            {"Line Item": "Total Liabilities + Equity", "Amount ($)": total_equity},
        ])
        st.dataframe(bal_df, use_container_width=True, hide_index=True)
        if abs(total_assets - total_equity) < 0.01:
            st.success("Balance check passed: Assets = Liabilities + Equity.")
        else:
            st.error("Balance check mismatch — inspect opening balances.")

    st.divider()
    st.markdown("**Decision Memo Log**")
    with st.form("decision_memo_form"):
        d_q = st.text_input("Decision question", "Should we raise price to the capacity corner or add staff hours?")
        d_alt = st.text_area("Compare baseline with 2 alternatives (cite 2 reports)")
        d_pred = st.text_input("Predicted measurable outcome")
        d_owner = st.text_input("Owner", "Team Lead")
        if st.form_submit_button("Save Decision Memo"):
            state["decisions"].append({
                "snapshot": f"v{state['state_version']}",
                "question": d_q,
                "alternatives": d_alt,
                "prediction": d_pred,
                "owner": d_owner,
            })
            st.success("Decision memo saved to snapshot.")
    if state["decisions"]:
        st.dataframe(pd.DataFrame(state["decisions"]), use_container_width=True)

# --- Tab 5: Marketing Studio (Stage 2) ---
with tabs[4]:
    st.subheader("Marketing Studio (Advertising Has a Cost)")
    st.caption("Drafts do not charge expenses. Launching records one itemized expense per unique campaign_id.")
    mc1, mc2 = st.columns(2)
    with mc1:
        camp_id = st.text_input("Campaign ID", "CAMP-ROB3-01")
        audience = st.text_input("Target Audience", "STEM clubs and hobbyist robotics builders")
        design_hrs = st.number_input("Design Labor Hours", min_value=0.0, value=2.0, step=0.5)
        design_rate = st.number_input("Labor Rate ($/hr)", min_value=0.0, value=15.0, step=1.0)
        assets_cost = st.number_input("Licensed Assets ($)", min_value=0.0, value=10.0, step=5.0)
        print_qty = st.number_input("Print Quantity", min_value=0, value=50, step=10)
        print_unit = st.number_input("Print Cost ($/flyer)", min_value=0.0, value=0.5, step=0.1)
        placement = st.number_input("Distribution / Placement ($)", min_value=0.0, value=35.0, step=5.0)
        conversions = st.number_input("Attributed Conversions (simulated)", min_value=0, value=0, step=1)
    with mc2:
        total_camp_cost = design_hrs * design_rate + assets_cost + print_qty * print_unit + placement
        cac = f"${total_camp_cost / conversions:,.2f}" if conversions > 0 else "N/A (0 conversions)"
        st.metric("Total Campaign Cost", f"${total_camp_cost:,.2f}")
        st.metric("Acquisition Cost (CAC)", cac)
        flyer_copy = st.text_area(
            "Editable Flyer / Social Copy",
            f"Build Your Own Robot Kit!\nAudience: {audience}\nKit Price: ${state['base_price']:.0f}/kit\nFictional Career Venture Lab simulation.",
            height=130,
        )
        if st.button("Simulate Launch & Record Campaign Expense Once"):
            if camp_id in state["launched_campaign_ids"]:
                st.error(f"Duplicate launch rejected: {camp_id} was already recorded.")
            else:
                state["campaigns"].append({
                    "campaign_id": camp_id,
                    "cost": float(money(total_camp_cost)),
                    "conversions": int(conversions),
                    "cac": cac,
                    "copy": flyer_copy,
                })
                state["launched_campaign_ids"].append(camp_id)
                state["ad_cost"] += float(money(total_camp_cost))
                st.success(f"Launched {camp_id}! Added ${total_camp_cost:,.2f} to own advertising cost.")

    if state["campaigns"]:
        st.dataframe(pd.DataFrame(state["campaigns"])[["campaign_id", "cost", "conversions", "cac"]], use_container_width=True)

# --- Tab 6: Practice Quizzes (Stage 3) ---
with tabs[5]:
    st.subheader("Snapshot-Based Practice Quiz (Deterministic Keys)")
    st.caption(f"Frozen Snapshot: **{state['snapshot_id']}** | **v{state['state_version']}** | Course: **AP Calculus ({state['selected_level']})**")
    with st.expander("Question 1: Capacity Corner Price", expanded=True):
        st.write(f"With $a = {a}$, $b = {b:.5f}$, and capacity = {cap}, find the corner price $p = (a - \text{{cap}})/b$.")
        u1 = st.number_input("Your answer ($)", value=0.0, step=1.0, key="q1_in")
        if st.button("Check Q1"):
            if abs(u1 - corner_p) < 0.5:
                st.success(f"Correct! $p = ({a} - {cap}) / {b:.5f} = \${corner_p:.2f}$.")
            else:
                st.error(f"Not quite. Expected: ${corner_p:.2f}.")

    with st.expander("Question 2: Accumulated Campaign Profit (Integration)"):
        st.write("For $r(t)=100+20t$ and $c(t)=60+5t$ ($/day) over $0 \le t \le 10$, what is the net accumulated profit?")
        u2 = st.number_input("Your answer ($)", value=0.0, step=50.0, key="q2_in")
        if st.button("Check Q2"):
            if abs(u2 - 1150.0) < 0.5:
                st.success("Correct! Revenue = $2,000, Cost = $850, Net Profit = $1,150.")
            else:
                st.error("Not quite. Integrate $r(t) - c(t) = 40 + 15t$ from 0 to 10. Expected: $1,150.")

    with st.expander("Question 3: Failed Builds & Inventory Rule"):
        st.write("In ROB-3, if a kit fails assembly due to a defect, how is its component cost treated?")
        u3 = st.radio("Select one:", ["Refunded by supplier", "Consumed as variable expense with $0 revenue", "Not counted anywhere"], key="q3_in")
        if st.button("Check Q3"):
            if u3 == "Consumed as variable expense with $0 revenue":
                st.success("Correct! Variable expense applies to every attempted kit, while revenue only applies to sold kits.")
            else:
                st.error("Not quite. Failed kits still consume components and variable costs.")

# --- Tab 7: Cross-Course Connections (Stage 3) ---
with tabs[6]:
    st.subheader("Cross-Course Connections Panel")
    st.dataframe(pd.DataFrame(state["cross_course"]), use_container_width=True, hide_index=True)
    with st.form("add_cc"):
        cc_subj = st.text_input("Subject")
        cc_con = st.text_input("Named Concept")
        cc_use = st.text_input("Business Use")
        cc_art = st.text_input("Supporting Artifact / Source")
        cc_lvl = st.selectbox("Complexity", ["Identify a concept", "Apply and compare", "Critique evidence and defend trade-offs"])
        if st.form_submit_button("Add Cross-Course Connection"):
            if cc_subj and cc_con:
                state["cross_course"].append({
                    "subject": cc_subj,
                    "concept": cc_con,
                    "business_use": cc_use,
                    "artifact": cc_art,
                    "complexity": cc_lvl,
                })
                st.success("Added connection!")
                st.rerun()

# --- Tab 8: Fixture Tests ---
with tabs[7]:
    st.subheader("Fixture-Test Mode (capacity_override enabled)")
    st.warning("Fixture mode deliberately overrides derived capacity with sample values from the 3-month fixture.")
    if st.button("Replay monthly_fixture.csv (3 months)"):
        df_fix = pd.read_csv(io.StringIO(EMBEDDED_MONTHLY_FIXTURE_CSV))
        cash = 5000.0
        stock = 100
        rows = []
        for _, r in df_fix.iterrows():
            out = compute_rob_month(
                requested=int(r["requested"]),
                base_price=120.0,
                staff_hours=90.0,
                hours_per_unit=3.0,
                opening_stock_units=stock,
                restock_units=0,
                component_unit_cost=30.0,
                defect_rate=0.0,
                noncomp_var_per_unit=35.0,
                fixed_total=600.0,
                ad_cost=float(r["ad_cost"]),
                opening_cash=cash,
                capacity_override=int(r["capacity_override"]),
            )
            cash = out["closing_cash"]
            stock = out["ending_stock_units"]
            rows.append({"month": r["month"], **out})
        st.dataframe(pd.DataFrame(rows)[["month", "sold", "revenue", "total_expense", "profit", "closing_cash", "ending_stock_units"]], use_container_width=True)
