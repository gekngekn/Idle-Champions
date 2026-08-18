import asyncio
import requests
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse
from collections import defaultdict

app = FastAPI(title="Idle Champions Optimizer")

# --- HTML TEMPLATE ---
HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Idle Champions Roster Optimizer</title>
    <style>
        body { font-family: system-ui, -apple-system, sans-serif; background: #1e1e2e; color: #cdd6f4; padding: 2rem; display: flex; justify-content: center; }
        .container { background: #313244; padding: 2rem; border-radius: 12px; width: 100%; max-width: 800px; box-shadow: 0 4px 6px rgba(0,0,0,0.3); }
        h1 { margin-top: 0; color: #89b4fa; }
        label { display: block; margin-bottom: 0.5rem; font-weight: bold; color: #bac2de; }
        input, select, button { width: 100%; box-sizing: border-box; margin-bottom: 1.5rem; padding: 0.75rem; border-radius: 6px; border: 1px solid #45475a; background: #181825; color: #cdd6f4; font-size: 1rem; }
        button { background: #89b4fa; color: #1e1e2e; font-weight: bold; border: none; cursor: pointer; transition: background 0.2s; }
        button:hover { background: #74c7ec; }
        .grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 1rem; margin-top: 2rem; }
        .slot { background: #45475a; padding: 1rem; border-radius: 8px; text-align: center; border-left: 4px solid #89b4fa; }
        .slot-name { font-weight: bold; font-size: 1.1rem; margin-bottom: 0.25rem; }
        .slot-stats { font-size: 0.85rem; color: #a6adc8; }
        .error { background: #f38ba8; color: #1e1e2e; padding: 1rem; border-radius: 6px; margin-bottom: 1rem; font-weight: bold; }
    </style>
</head>
<body>
    <div class="container">
        <h1>Formation Optimizer</h1>
        <form method="POST" action="/optimize">
            <label>CNE User ID</label>
            <input type="text" name="user_id" required placeholder="e.g., 123456" value="__USER_ID__">
            
            <label>CNE Hash</label>
            <input type="password" name="user_hash" required placeholder="Found in localSettings.json or support URL" value="__USER_HASH__">
            
            <label>Optimization Goal</label>
            <select name="mode">
                <option value="bud" __SEL_BUD__>Deep Push (Max BUD)</option>
                <option value="speed" __SEL_SPEED__>Gem & Speed Farm</option>
                <option value="gold" __SEL_GOLD__>Azaka Gold Farm</option>
            </select>
            
            <button type="submit">Analyze Roster & Optimize</button>
        </form>
        __RESULT_HTML__
    </div>
</body>
</html>
"""

def render_template(uid="", uhash="", mode="bud", result_html=""):
    """Helper to inject variables safely without breaking CSS brackets"""
    template = HTML_TEMPLATE
    template = template.replace("__USER_ID__", uid)
    template = template.replace("__USER_HASH__", uhash)
    template = template.replace("__SEL_BUD__", "selected" if mode == "bud" else "")
    template = template.replace("__SEL_SPEED__", "selected" if mode == "speed" else "")
    template = template.replace("__SEL_GOLD__", "selected" if mode == "gold" else "")
    template = template.replace("__RESULT_HTML__", result_html)
    return template


# --- DATA FETCHING ENGINE ---
def fetch_champion_metadata():
    """Fetches static tags, roles, and seat IDs from the community API."""
    try:
        resp = requests.get("https://ic.byteglow.com/api/champions", timeout=5)
        if resp.status_code == 200:
            return {c["id"]: c for c in resp.json()}
    except Exception as e:
        print(f"Failed to fetch metadata: {e}")
    return {}

def fetch_player_save(user_id: str, user_hash: str):
    """Authenticates with CNE servers to download live roster and gear levels."""
    payload = {
        "call": "getuserdetails", "user_id": user_id, "hash": user_hash,
        "instance_id": "1", "language_id": "1", "timestamp": "0",
        "request_id": "0", "network_id": "11", "v": "999"
    }
    
    # Check multiple load balancers to ensure connection
    for i in range(1, 10):
        url = f"http://ps{i}.idlechampions.com/~idledragons/post.php"
        try:
            resp = requests.post(url, data=payload, timeout=3)
            data = resp.json()
            if data.get("success"):
                return data
        except Exception:
            continue
    return None

# --- OPTIMIZATION LOGIC ---
def calculate_roster_scores(save_data: dict, meta_db: dict, mode: str):
    heroes = save_data.get("details", {}).get("heroes", [])
    loot = save_data.get("details", {}).get("loot", [])
    
    # Calculate average Item Level (ilvl) per champion
    ilvl_map = defaultdict(list)
    for item in loot:
        ilvl_map[item["hero_id"]].append(item.get("amount", 1))
    avg_ilvl = {hid: (sum(lvls)/len(lvls) if lvls else 1) for hid, lvls in ilvl_map.items()}

    roster = []
    for h in heroes:
        if not h.get("owned"): continue
        hid = h["hero_id"]
        meta = meta_db.get(hid, {})
        
        name = meta.get("name", f"Hero {hid}")
        seat = meta.get("seat_id", (hid % 12) + 1)
        roles = meta.get("roles", [])
        
        base_ilvl = avg_ilvl.get(hid, 1)
        score = base_ilvl  # Base strength scales with gear
        
        # Heuristic Mode Weights
        if mode == "bud":
            if "DPS" in roles: score += 100000
            if "Support" in roles: score += 50000
        elif mode == "speed":
            if "Speed" in roles: score += 500000
        elif mode == "gold":
            if "Gold Find" in roles: score += 500000
            
        roster.append({"id": hid, "name": name, "seat": seat, "ilvl": base_ilvl, "score": score, "level": h.get("level", 0)})
        
    # Sort by highest score potential
    return sorted(roster, key=lambda x: x["score"], reverse=True)

def build_formation(sorted_roster: list, max_slots=9):
    """Greedy constraint solver preventing bench-seat overlaps."""
    formation = []
    used_seats = set()
    
    for champ in sorted_roster:
        if len(formation) >= max_slots:
            break
        if champ["seat"] not in used_seats:
            formation.append(champ)
            used_seats.add(champ["seat"])
            
    return formation

# --- ROUTES ---
@app.get("/", response_class=HTMLResponse)
async def index():
    return render_template()

@app.post("/optimize", response_class=HTMLResponse)
async def optimize(request: Request):
    form = await request.form()
    uid = form.get("user_id", "").strip()
    uhash = form.get("user_hash", "").strip()
    mode = form.get("mode", "bud")
    
    meta_db = fetch_champion_metadata()
    save_data = fetch_player_save(uid, uhash)
    
    if not save_data:
        err = "<div class='error'>Failed to connect to CNE servers. Check your User ID and Hash.</div>"
        return render_template(uid, uhash, mode, err)
    
    # Execute solver
    scored_roster = calculate_roster_scores(save_data, meta_db, mode)
    best_formation = build_formation(scored_roster, max_slots=9) # Defaulting to Sword Coast 9-slot map
    
    # Render results
    grid_html = "<div class='grid'>"
    for champ in best_formation:
        grid_html += f"""
        <div class='slot'>
            <div class='slot-name'>{champ['name']}</div>
            <div class='slot-stats'>Seat {champ['seat']} | Avg ilvl: {champ['ilvl']:.0f}</div>
        </div>"""
    grid_html += "</div>"
    
    result_ui = f"<h2>Recommended Formation ({len(best_formation)}/9 Slots Filled)</h2>{grid_html}"
    
    return render_template(uid, uhash, mode, result_ui)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)