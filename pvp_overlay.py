# -*- coding: utf-8 -*-
"""
AION 2 - PvP Overlay (le os logs do Quest Log, nao mexe no jogo)
- Inimigos por perto (nome, classe, CP, GS, legiao)
- Ultimo que te matou / ultimo que voce matou
- Historico salvo em pvp_history.csv
Arraste a janela com o botao esquerdo. Clique direito = fechar.
"""
import os, sys, json, glob, time, csv, datetime

APP_VERSION = "1.1.0"
REPO = "gustavosarti/AION2-OVERLAY-FOR-QUESTLOG"

LOG_DIR = os.path.join(os.environ.get("APPDATA", ""), "Questlog", "aion-2", "combat-logs")
if getattr(sys, "frozen", False):          # rodando como .exe (PyInstaller)
    APPDIR = os.path.dirname(sys.executable)
    HERE = getattr(sys, "_MEIPASS", APPDIR)   # icones embutidos no .exe
else:
    APPDIR = HERE = os.path.dirname(os.path.abspath(__file__))
# dados do usuario ficam em %APPDATA%\AionPvPOverlay (nao bagunca a pasta do .exe)
DATA_DIR = os.path.join(os.environ.get("APPDATA") or APPDIR, "AionPvPOverlay")
try: os.makedirs(DATA_DIR, exist_ok=True)
except Exception: DATA_DIR = APPDIR
for _n in ("config.json", "pvp_history.csv"):          # migra arquivos antigos que estavam ao lado do app
    _old, _new = os.path.join(APPDIR, _n), os.path.join(DATA_DIR, _n)
    if DATA_DIR != APPDIR and os.path.exists(_old) and not os.path.exists(_new):
        try: os.replace(_old, _new)
        except Exception: pass
HISTORY = os.path.join(DATA_DIR, "pvp_history.csv")
BOOTSTRAP_BYTES = 150 * 1024 * 1024
PVP_GAP = 600                        # 10 min sem PvP = nova sessao (igual Quest Log)   # le os ultimos 30 MB ao abrir
DMG_WINDOW = 15                      # segundos para considerar "em luta"
MAX_ROWS = 10

silent_flag = [False]  # True durante a leitura inicial (nao conta K/D)

class State:
    def __init__(self):
        self.reset_all()
    def reset_all(self):
        self.players = {}      # entity -> dict
        self.active = set()    # entities currently spawned
        self.self_ent = None
        self.self_info = None
        self.my_server = None
        self.party = set()     # player ids in roster
        self.hostile = {}      # entity -> last time damage exchanged with me
        self.owner = {}        # invocacao -> dono
        self.last_hit = {}     # alvo -> (atacante, instante, skill)
        self.last_hit_me = {}  # entity -> last time it damaged me
        self.i_hit = {}        # entity -> last time I damaged it
        self.last_killer = None
        self.last_kill = None
        self.kills = 0; self.assists = 0; self.deaths = 0
        self.currency = {}      # item -> quantidade atual
        self.season_points = None
        self.session_start = None; self.last_pvp = None
        self.base_cur = {}; self.base_season = None
    def reset_map(self):
        self.active.clear(); self.hostile.clear()

    def start_session(self, at):
        self.session_start = at; self.last_pvp = at
        self.kills = self.deaths = self.assists = 0
        self.base_cur = dict(self.currency); self.base_season = self.season_points

    auto_session = False   # False = conta desde que o app foi aberto (ou "Zerar contadores")

    def pvp_activity(self, at):
        if self.auto_session and (self.last_pvp is None or at - self.last_pvp > PVP_GAP):
            self.start_session(at)
        self.last_pvp = at

    def gains(self, ap_item):
        for k, v in self.currency.items(): self.base_cur.setdefault(k, v)
        if self.base_season is None: self.base_season = self.season_points
        ap = self.currency.get(ap_item, 0) - self.base_cur.get(ap_item, self.currency.get(ap_item, 0))
        rk = (self.season_points - self.base_season) if (self.season_points is not None and self.base_season is not None) else 0
        kin = self.currency.get(930100001, 0) - self.base_cur.get(930100001, self.currency.get(930100001, 0))
        return ap, rk, kin

    def is_enemy(self, ent):
        p = self.players.get(ent)
        if not p or p.get("self"): return False
        if p.get("id") in self.party: return False
        if ent in self.hostile: return True
        return self.my_server is not None and p.get("server") != self.my_server

    def handle(self, o, on_event=None):
        t = o.get("type"); at = o.get("at", 0) / 1000.0
        if t == "player":
            ent = o["entity"]; self.players[ent] = o; self.active.add(ent)
            if o.get("self"):
                self.self_ent = ent; self.self_info = o; self.my_server = o.get("server")
        elif t == "player-update" and self.self_info:
            self.self_info.update({k: v for k, v in o.items() if k not in ("type", "at")})
        elif t == "inventory":
            for st_ in o.get("stacks", []):
                if str(st_.get("item", "")).startswith("9301"): self.currency[st_["item"]] = st_.get("count", 0)
        elif t == "inventory-update":
            for st_ in o.get("stacks", []):
                if str(st_.get("item", "")).startswith("9301"): self.currency[st_["item"]] = st_.get("count", 0)
        elif t == "abyss-season":
            if self.self_info is None or o.get("name") == self.self_info.get("name"):
                self.season_points = o.get("points", self.season_points)
        elif t == "roster":
            self.party = {m.get("id") for m in o.get("members", [])}
        elif t == "map":
            self.reset_map()
        elif t == "spawn" and o.get("owner"):
            self.owner[o["entity"]] = o["owner"]
        elif t == "removed":
            self.active.discard(o.get("entity"))
        elif t in ("damage", "damage-over-time"):
            a, g = o.get("actor"), o.get("target")
            a = self.owner.get(a, a)     # dano de invocacao conta para o dono
            if g is not None and a is not None:
                lst = self.last_hit.setdefault(g, [])
                lst.append((a, at, o.get("skill")))
                if len(lst) > 30: del lst[:-30]
            if self.self_ent is None: return
            if g == self.self_ent and a in self.players and not self.players[a].get("self"):
                self.hostile[a] = at; self.last_hit_me[a] = at; self.pvp_activity(at)
            elif a == self.self_ent and g in self.players and not self.players[g].get("self"):
                self.hostile[g] = at; self.i_hit[g] = at; self.pvp_activity(at)
        elif t == "death":
            victim, killer = o.get("entity"), o.get("killer")
            if self.self_ent is None: return
            if killer is None:                       # campo de batalha: o evento vem sem "killer"
                recent = [h for h in self.last_hit.get(victim, []) if at - h[1] <= 5]
                sk = o.get("skill")
                same = [h for h in recent if sk is not None and h[2] == sk]   # quem usou a skill do golpe final
                if same: killer = same[-1][0]
                elif sk is None and recent: killer = recent[-1][0]
            self.last_hit.pop(victim, None)
            killer = self.owner.get(killer, killer)
            if victim == self.self_ent:
                k = killer if killer in self.players else None
                if k is None and self.last_hit_me:
                    cand = max(self.last_hit_me, key=self.last_hit_me.get)
                    if at - self.last_hit_me[cand] <= 10: k = cand
                if k is not None:
                    self.last_killer = (dict(self.players[k]), at)
                    if on_event: on_event("morte", self.players[k], at)
                self.deaths += 1
            elif victim in self.players and not self.players[victim].get("self"):
                mine = killer == self.self_ent
                assist = (not mine) and (at - self.i_hit.get(victim, -1e9) <= 10)
                if mine or assist:
                    self.last_kill = (dict(self.players[victim]), at, mine)
                    if mine: self.kills += 1
                    else: self.assists += 1
                    if on_event: on_event("abate" if mine else "assistencia", self.players[victim], at)

    def nearby_enemies(self):
        ents = [e for e in self.active if self.is_enemy(e)]
        return sorted((self.players[e] for e in ents), key=lambda p: -p.get("combatPower", 0))

def newest_log():
    files = glob.glob(os.path.join(LOG_DIR, "*.ndjson"))
    return max(files, key=os.path.getmtime) if files else None

class Tailer:
    def __init__(self, state, on_event):
        self.state, self.on_event = state, on_event
        self.path = None; self.fh = None; self.buf = ""
    def open(self, path, bootstrap=True):
        if self.fh: self.fh.close()
        self.path = path; self.state.reset_all(); self.buf = ""
        self.fh = open(path, "r", encoding="utf-8", errors="ignore")
        size = os.path.getsize(path)
        if bootstrap and size > BOOTSTRAP_BYTES:
            self.fh.seek(size - BOOTSTRAP_BYTES); self.fh.readline()
        self.read(silent=True)
    def read(self, silent=False):
        silent_flag[0] = silent
        chunk = self.fh.read()
        if not chunk: return
        data = self.buf + chunk
        lines = data.split("\n"); self.buf = lines.pop()
        for l in lines:
            if not l.startswith("{"): continue
            try: o = json.loads(l)
            except Exception: continue
            self.state.handle(o, None if silent else self.on_event)
    def poll(self):
        n = newest_log()
        if n and n != self.path:
            self.open(n, bootstrap=(self.path is None)); return
        if self.fh: self.read()

def save_history(kind, p, at, me):
    new = not os.path.exists(HISTORY)
    with open(HISTORY, "a", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        if new: w.writerow(["data", "evento", "nome", "classe", "CP", "GS", "legiao", "servidor", "meu_CP"])
        w.writerow([datetime.datetime.fromtimestamp(at).strftime("%d/%m/%Y %H:%M:%S"), kind,
                    p.get("name"), p.get("class"), p.get("combatPower"), p.get("gearScore"),
                    p.get("legion", ""), p.get("server"), (me or {}).get("combatPower", "")])

def fmt_k(v):
    v = abs(v)
    return f"{v/1_000_000:.1f}M" if v >= 1_000_000 else (f"{v/1000:.1f}K" if v >= 1000 else str(int(v)))

def fmt_cp(v):
    return f"{v/1000:.1f}k" if isinstance(v, (int, float)) else "?"

def line(p, my_cp):
    cp = p.get("combatPower", 0); diff = cp - (my_cp or 0)
    sign = "+" if diff >= 0 else "-"
    leg = f" <{p['legion']}>" if p.get("legion") else ""
    return f"{p.get('name','?'):<14} {p.get('class','?')[:10]:<10} {fmt_cp(cp):>7} ({sign}{fmt_cp(abs(diff))}) GS {p.get('gearScore','?')}{leg}"

# ---------------- modo teste (sem janela) ----------------
if "--test" in sys.argv:
    st = State(); t = Tailer(st, lambda *a: None)
    path = sys.argv[sys.argv.index("--test") + 1] if len(sys.argv) > sys.argv.index("--test") + 1 else newest_log()
    t.open(path)
    me = st.self_info or {}
    print("arquivo:", os.path.basename(path)); print("eu:", me.get("name"), me.get("combatPower"), "servidor", st.my_server)
    print("ultimo que me matou:", st.last_killer and line(st.last_killer[0], me.get("combatPower")))
    print("ultimo abate:", st.last_kill and line(st.last_kill[0], me.get("combatPower")))
    en = st.nearby_enemies(); print(f"inimigos por perto ({len(en)}):")
    for p in en[:MAX_ROWS]: print("  ", line(p, me.get("combatPower")))
    sys.exit(0)

# ---------------- atualizacao automatica ----------------
def _ver(t):
    try: return tuple(int(x) for x in str(t).lstrip("vV").split("."))
    except Exception: return (0,)

def check_update():
    """Retorna (tag, url_do_exe, pagina) se houver versao mais nova no GitHub, senao None."""
    import urllib.request
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"User-Agent": "AionPvPOverlay", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=8) as r:
        j = json.load(r)
    tag = j.get("tag_name", "")
    if _ver(tag) <= _ver(APP_VERSION): return None
    url = next((a["browser_download_url"] for a in j.get("assets", []) if a.get("name", "").lower().endswith(".exe")), None)
    return tag, url, j.get("html_url")

def apply_update(url, on_done):
    """Baixa o novo .exe e troca o atual depois que o app fechar (via .bat temporario)."""
    import urllib.request, tempfile, subprocess
    exe = sys.executable
    tmp_dir = tempfile.gettempdir()
    new = os.path.join(tmp_dir, "AionPvPOverlay_update.exe")
    req = urllib.request.Request(url, headers={"User-Agent": "AionPvPOverlay"})
    with urllib.request.urlopen(req, timeout=60) as r, open(new, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b: break
            f.write(b)
    bat = os.path.join(tmp_dir, "AionPvPOverlay_update.bat")
    pids = [os.getpid()]
    try:
        if os.getppid() > 4: pids.append(os.getppid())   # processo "pai" do .exe (PyInstaller)
    except Exception: pass
    lines = ["@echo off", "setlocal", "set _MEIPASS2=", "set _PYI_APPLICATION_HOME_DIR=", "set _PYI_ARCHIVE_FILE=",
             "set _PYI_PARENT_PROCESS_LEVEL=", "set _PYI_SPLASH_IPC=", "set PYINSTALLER_RESET_ENVIRONMENT=1"]
    for i, pid in enumerate(pids):
        lines += [f":w{i}",
                  f'tasklist /NH /FI "PID eq {pid}" 2>nul | findstr /R /C:" {pid} " >nul',
                  f"if not errorlevel 1 (ping -n 2 127.0.0.1 >nul & goto w{i})"]
    lines += ["set n=0", ":mv",
              f'move /y "{new}" "{exe}" >nul 2>&1',
              "if not errorlevel 1 goto ok",
              "set /a n+=1",
              "if %n% geq 30 goto ok",
              "ping -n 2 127.0.0.1 >nul",
              "goto mv",
              ":ok",
              f'start "" "{exe}"',
              'del "%~f0"']
    with open(bat, "w", encoding="mbcs" if os.name == "nt" else "utf-8", errors="ignore") as f:
        f.write("\r\n".join(lines) + "\r\n")
    si = subprocess.STARTUPINFO(); si.dwFlags |= subprocess.STARTF_USESHOWWINDOW; si.wShowWindow = 0
    # O .exe novo nao pode herdar as variaveis do PyInstaller deste processo; senao ele tenta usar
    # a pasta _MEI temporaria do app antigo (ja apagada) e da "Failed to load Python DLL".
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_MEI", "_PYI", "PYINSTALLER"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    flags = 0x00000010 | 0x00000200        # CREATE_NEW_CONSOLE (escondido) | NEW_PROCESS_GROUP
    try:
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags | 0x01000000, startupinfo=si, close_fds=True, env=env)
    except Exception:
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags, startupinfo=si, close_fds=True, env=env)
    on_done()

# ---------------- janela ----------------
# Renderiza o overlay inteiro como uma imagem RGBA (texto suavizado, sombra, fundo com
# opacidade propria) e entrega ao Windows com UpdateLayeredWindow (transparencia por pixel).
import tkinter as tk
from PIL import Image, ImageDraw, ImageFont
import ctypes
from ctypes import wintypes
try: ctypes.windll.shcore.SetProcessDpiAwareness(1)
except Exception: pass

CLASSES = {
    "gladiator":    ("#6fd3ff", "Gladiador"),
    "templar":      ("#3b6dff", "Templário"),
    "assassin":     ("#8ef08a", "Assassino"),
    "ranger":       ("#2fa84f", "Ranger"),
    "sorcerer":     ("#a970ff", "Feiticeiro"),
    "elementalist": ("#ff7ac8", "Elementalista"),
    "cleric":       ("#f5d547", "Clérigo"),
    "chanter":      ("#ff9a3c", "Chanter"),
}
# paleta neutra (preto/grafite, como o Quest Log)
BORDER, BG, BG2, BOX = "#2b2c30", "#0f1012", "#17181b", "#222327"
STATBOX = "#1a1b1e"
AP_ITEM = 930100003      # Pontos do Abismo
PURPLE, GOLD = "#b38cff", "#e8c26a"   # caixas KILLS/DEATHS/ASSISTS (sempre escuras)
FG, DIM, ACCENT = "#eceef4", "#9aa0b5", "#d6aa50"
RED, GREEN, BLUE = "#ff6b6b", "#5fd38a", "#7fb3ff"

CONFIG = os.path.join(DATA_DIR, "config.json")
DEFAULTS = {"alpha": 0.85, "rows": 6, "show_diff": True, "show_legion": False,
            "lock": False, "history_mode": False, "x": 40, "y": 200}

def load_cfg():
    c = dict(DEFAULTS)
    try:
        with open(CONFIG, encoding="utf-8") as f: c.update(json.load(f))
    except Exception: pass
    c.pop("show_gs", None); return c

def save_cfg(c):
    try:
        with open(CONFIG, "w", encoding="utf-8") as f: json.dump(c, f, indent=1)
    except Exception: pass

def rgb(h): return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
def mix(c1, c2, t): return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))
def ease_out(t): return 1 - (1 - t) ** 3
def ease_back(t, k=1.7): t -= 1; return 1 + (k + 1) * t ** 3 + k * t ** 2
def prog(t0, dur):
    """0..1 enquanto a animacao roda, None quando terminou."""
    if t0 is None: return None
    p = (time.time() - t0) / dur
    return p if 0 <= p < 1 else None

# ---------- Win32 ----------
class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_byte), ("BlendFlags", ctypes.c_byte),
                ("SourceConstantAlpha", ctypes.c_byte), ("AlphaFormat", ctypes.c_byte)]
class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]
user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
user32.GetDC.restype = wintypes.HDC
user32.GetWindowLongW.restype = ctypes.c_long
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateDIBSection.restype = wintypes.HBITMAP
gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.UpdateLayeredWindow.argtypes = [wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
                                       wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.DWORD,
                                       ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]

def push_layered(hwnd, img, x, y, opacity=255):
    w, h = img.size
    data = img.convert("RGBa").tobytes("raw", "BGRa")   # BGRA pre-multiplicado
    sdc = user32.GetDC(0); mdc = gdi32.CreateCompatibleDC(sdc)
    bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    bits = ctypes.c_void_p()
    hbmp = gdi32.CreateDIBSection(sdc, ctypes.byref(bi), 0, ctypes.byref(bits), None, 0)
    ctypes.memmove(bits, data, len(data))
    old = gdi32.SelectObject(mdc, hbmp)
    blend = BLENDFUNCTION(0, 0, max(0, min(255, int(opacity))), 1)
    ok = user32.UpdateLayeredWindow(hwnd, sdc, ctypes.byref(wintypes.POINT(x, y)), ctypes.byref(wintypes.SIZE(w, h)),
                                    mdc, ctypes.byref(wintypes.POINT(0, 0)), 0, ctypes.byref(blend), 2)
    gdi32.SelectObject(mdc, old); gdi32.DeleteObject(hbmp); gdi32.DeleteDC(mdc); user32.ReleaseDC(0, sdc)
    return ok

def round_window(win, radius=10):
    try:
        win.update_idletasks()
        w, h = win.winfo_width(), win.winfo_height()
        rad = max(8, int(radius * win.winfo_fpixels("1i") / 96))
        user32.SetWindowRgn(int(win.wm_frame(), 16), gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, rad, rad), True)
    except Exception: pass

FONT_DIR = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
def font(size, bold=False, sym=False):
    names = (["seguisym.ttf"] if sym else []) + (["segoeuib.ttf", "arialbd.ttf"] if bold else ["segoeui.ttf", "arial.ttf"])
    for n in names:
        try: return ImageFont.truetype(os.path.join(FONT_DIR, n), size)
        except Exception: pass
    return ImageFont.load_default()


class App:
    def __init__(self):
        self.cfg = load_cfg()
        self.st = State()
        self.tail = Tailer(self.st, self.on_event)
        self.st.auto_session = bool(self.cfg.get("history_mode"))
        self.root = tk.Tk(); r = self.root
        r.overrideredirect(True); r.attributes("-topmost", True); r.configure(bg="black")
        self.s = r.winfo_fpixels("1i") / 96.0
        self.pos = [int(self.cfg["x"]), int(self.cfg["y"])]
        r.geometry(f"10x10+{self.pos[0]}+{self.pos[1]}"); r.update_idletasks()
        self.hwnd = int(r.wm_frame(), 16)
        ex = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(self.hwnd, -20, ex | 0x80000 | 0x80)   # LAYERED | TOOLWINDOW
        S = lambda v: max(1, round(v * self.s))
        self.S = S
        self.f = {"title": font(S(12), True), "big": font(S(20), True), "cap": font(S(9), True),
                  "small": font(S(10)), "name": font(S(12), True), "btn": font(S(13), sym=True)}
        self.icons = self.load_icons(S(16))
        self.hits = []; self.hover = None; self.pop = None; self.cfg_win = None
        self._last_key = None; self._img = None; self._view = None
        self.fx = {}            # efeito -> instante de inicio
        self.appear = {}        # id do inimigo -> instante em que apareceu
        self._seen = set(); self._prev = None
        self.press_fx = None    # (tipo, dado, inicio)
        self._fonts = {}; self._looping = False
        self.t_open = time.time()
        self.update = None; self.update_state = ""   # "", "baixando", "erro"
        import threading
        def _chk():
            try: self.update = check_update()
            except Exception: self.update = None
            self._last_key = None
        threading.Thread(target=_chk, daemon=True).start()
        for ev, fn in (("<ButtonPress-1>", self.press), ("<B1-Motion>", self.motion_drag),
                       ("<ButtonRelease-1>", self.release), ("<Motion>", self.motion), ("<Leave>", self.leave)):
            r.bind(ev, fn)
        self.tick()

    # ---------------- recursos ----------------
    def load_icons(self, px):
        icons = {}
        # prioridade: %APPDATA%\AionPvPOverlay\icons  >  pasta "icons" ao lado do .exe  >  icones embutidos
        folders = [os.path.join(DATA_DIR, "icons"), os.path.join(APPDIR, "icons"), os.path.join(HERE, "icons")]
        for cls in CLASSES:
            folder = next((fo for fo in folders if glob.glob(os.path.join(fo, cls + ".*")) or
                           glob.glob(os.path.join(fo, "render", cls + "_*.png"))), folders[-1])
            cands = glob.glob(os.path.join(folder, "render", cls + "_*.png")) or \
                    [p for p in glob.glob(os.path.join(folder, cls + ".*")) if p.lower().endswith((".png", ".webp", ".jpg", ".jpeg", ".gif"))]
            if not cands: continue
            def sz(p):
                try: return int(os.path.splitext(p)[0].rsplit("_", 1)[1])
                except Exception: return 9999
            path = min(cands, key=lambda p: abs(sz(p) - px * 2))
            try: icons[cls] = Image.open(path).convert("RGBA").resize((px, px), Image.LANCZOS)
            except Exception: pass
        return icons

    def on_event(self, kind, p, at):
        try: save_history(kind, p, at, self.st.self_info)
        except Exception: pass

    # ---------------- desenho ----------------
    def text(self, img, xy, s, f, color, anchor="la", shadow=True, alpha=255):
        if not s: return 0
        x, y = xy
        l, t, rr, b = f.getbbox(s, anchor=anchor)
        w, h = rr - l + 2, b - t + 2
        if shadow:
            sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ImageDraw.Draw(sh).text((-l, -t), s, font=f, fill=(0, 0, 0, int(190 * alpha / 255)), anchor=anchor)
            img.alpha_composite(sh, (int(x + l + 1), int(y + t + 1)))
        c = rgb(color)
        layer = Image.new("RGBA", (w, h), c + (0,))
        ImageDraw.Draw(layer).text((-l, -t), s, font=f, fill=c + (alpha,), anchor=anchor)
        img.alpha_composite(layer, (int(x + l), int(y + t)))
        return rr - l

    def fz(self, px, bold=True):
        k = (int(px), bold)
        if k not in self._fonts: self._fonts[k] = font(int(px), bold)
        return self._fonts[k]

    def fit(self, s, f, maxw):
        if f.getlength(s) <= maxw: return s
        while s and f.getlength(s + "…") > maxw: s = s[:-1]
        return s + "…"

    def render(self, view):
        S = self.S; f = self.f; st = self.st
        a = int(round(self.cfg["alpha"] * 255)); af = max(a, 1)   # alpha 1 = invisivel mas clicavel
        me, my_cp, players, n_en, err, el = view["me"], view["my_cp"], view["players"], view["n_en"], view["err"], view["el"]
        rows = int(self.cfg["rows"]); en = players[2:]
        W = S(272); PAD = S(10); ROWH = S(22)
        n_list = sum(1 for p in en if p)
        H = S(30) + S(58) + 2 * ROWH + S(8) + S(24) + (n_list * ROWH + S(6) if n_list else 0) + S(4)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
        rad = S(10)
        d.rounded_rectangle((0, 0, W - 1, H - 1), rad, fill=rgb(BG) + (af,), outline=rgb(BORDER) + (min(255, a + 40) if a else 1,))
        for key, col in (("deaths", RED), ("kills", GREEN)):
            p = prog(self.fx.get(key), 0.9)
            if p is not None:
                g = 1 - ease_out(p)
                d.rounded_rectangle((0, 0, W - 1, H - 1), rad, outline=rgb(col) + (int(255 * g),), width=max(1, S(2)))
        # cabecalho
        d.rounded_rectangle((1, 1, W - 2, S(30)), rad, fill=rgb(BG2) + (af,))
        d.rectangle((1, S(18), W - 2, S(30)), fill=rgb(BG2) + (af,))
        hits = []
        title = f"PvP · {el//3600:d}:{el%3600//60:02d}:{el%60:02d}" if el >= 3600 else f"PvP · {el//60:02d}:{el%60:02d}"
        tw = self.text(img, (PAD, S(15)), title, f["title"], FG, "lm")
        gx = PAD + tw + S(10)
        if self.cfg.get("lock"):   # cadeado: posicao travada
            lx, ly = PAD + tw + S(8), S(15)
            d.rounded_rectangle((lx, ly - S(1), lx + S(9), ly + S(6)), S(1), fill=rgb(ACCENT) + (255,))
            d.arc((lx + S(1.5), ly - S(6), lx + S(7.5), ly + S(2)), 180, 360, fill=rgb(ACCENT) + (255,), width=max(1, S(1.6)))
            gx += S(14)
        limit = W - S(16) - 1 * S(24) - S(14)
        for val, col, tag in ():   # indicadores de pontos removidos (o Quest Log nao grava esses dados)
            need = S(9) + f["cap"].getlength(f"+{fmt_k(abs(val))}")
            if gx + need > limit: break
            d.ellipse((gx, S(15) - S(3), gx + S(6), S(15) + S(3)), fill=rgb(col) + (255,))
            gx += S(9)
            gx += self.text(img, (gx, S(15)), f"{'-' if val < 0 else '+'}{fmt_k(abs(val))}", f["cap"], col, "lm") + S(8)
        if self.update:
            label = {"baixando": "Baixando…", "erro": "Erro ao atualizar"}.get(self.update_state, f"\u2B06 {self.update[0]}")
            fw = f["cap"].getlength(label) + S(14)
            ux1 = W - S(16) - 1 * S(24) - S(16); ux0 = ux1 - fw
            hv = self.hover == "update"
            d.rounded_rectangle((ux0, S(7), ux1, S(23)), S(8), fill=rgb(ACCENT if hv else BOX) + (255,), outline=rgb(ACCENT) + (255,))
            self.text(img, ((ux0 + ux1) / 2, S(15)), label, f["cap"], "#17130a" if hv else ACCENT, "mm", shadow=False)
            hits.append((ux0, S(5), ux1, S(25), "update", None))
        for i, (sym, kind, hc) in enumerate((("\u2715", "close", RED), ("\u2699", "cfg", ACCENT))):
            cx = W - S(16) - i * S(24)
            on = kind == "hist" and self.cfg.get("history_mode")
            if self.hover == kind:
                d.ellipse((cx - S(11), S(15) - S(11), cx + S(11), S(15) + S(11)), fill=rgb(BOX) + (220,))
            pp = prog(self.press_fx[2], 0.25) if (self.press_fx and self.press_fx[0] == kind) else None
            if pp is not None:
                r_ = S(11) + S(6) * ease_out(pp)
                d.ellipse((cx - r_, S(15) - r_, cx + r_, S(15) + r_), outline=rgb(hc) + (int(200 * (1 - pp)),), width=max(1, S(2)))
            self.text(img, (cx, S(15)), sym, f["btn"], hc if (self.hover == kind or on) else DIM, "mm")
            hits.append((cx - S(11), S(3), cx + S(11), S(27), kind, None))
        # contadores
        y = S(36); gap = S(6); bw = (W - 2 * PAD - 2 * gap) / 3
        for i, (val, cap, col) in enumerate(((st.kills, "KILLS", GREEN), (st.deaths, "DEATHS", RED), (st.assists, "ASSISTS", BLUE))):
            x0 = PAD + i * (bw + gap)
            p = prog(self.fx.get(("kills", "deaths", "assists")[i]), 0.9)
            g = (1 - ease_out(p)) if p is not None else 0
            fill = mix(rgb(STATBOX), rgb(col), 0.35 * g)
            d.rounded_rectangle((x0, y, x0 + bw, y + S(50)), S(6), fill=fill + (max(a, 200),),
                                outline=rgb(col) + (int(255 * g),) if g else None, width=max(1, S(2)))
            pop = 0
            if p is not None and p < 0.45: pop = ease_back(p / 0.45) if p < 0.2 else 1 - (p - 0.2) / 0.25
            size = S(20) * (1 + 0.28 * max(0, min(1, pop)) if p is not None and p < 0.45 else 1)
            self.text(img, (x0 + bw / 2, y + S(20)), str(val), self.fz(size), col, "mm")
            self.text(img, (x0 + bw / 2, y + S(41)), cap, f["cap"], DIM, "mm")
        y += S(58)
        # linhas
        def row(y, p, title=None, fxkey=None, fxcol=None):
            x = PAD
            al = 255
            if fxkey:
                q = prog(self.fx.get(fxkey), 1.2)
                if q is not None:
                    d.rounded_rectangle((S(4), y + 1, W - S(4), y + ROWH - 1), S(5), fill=rgb(fxcol) + (int(80 * (1 - ease_out(q))),))
            if p is not None and not title:
                q = prog(self.appear.get(p.get("id")), 0.6)
                if q is not None:
                    col_ = rgb(CLASSES.get(p.get("class"), (DIM, ""))[0])
                    d.rounded_rectangle((S(4), y + 1, W - S(4), y + ROWH - 1), S(5), fill=col_ + (int(60 * (1 - q)),))
                    al = int(255 * min(1, q / 0.35)); x += int(S(10) * (1 - ease_out(min(1, q / 0.5))))
            if p is not None and self.press_fx and self.press_fx[0] == "row" and self.press_fx[1] is p:
                q = prog(self.press_fx[2], 0.3)
                if q is not None:
                    d.rounded_rectangle((S(4), y + 1, W - S(4), y + ROWH - 1), S(5), fill=(255, 255, 255, int(45 * (1 - q))))
            if title:
                self.text(img, (x, y + ROWH / 2), title, f["small"], DIM, "lm"); x += S(40)
            if p is None:
                self.text(img, (x, y + ROWH / 2), "-", f["name"], DIM, "lm"); return
            color = CLASSES.get(p.get("class"), (DIM, ""))[0]
            ic = self.icons.get(p.get("class"))
            if ic is not None:
                if al < 255:
                    ic = ic.copy(); ic.putalpha(ic.getchannel("A").point(lambda v: v * al // 255))
                img.alpha_composite(ic, (int(x), int(y + (ROWH - ic.height) / 2)))
            x += S(20)
            cp = p.get("combatPower", 0) or 0; diff = cp - (my_cp or 0)
            right = W - PAD
            if self.cfg["show_diff"]:
                dt = f"{'+' if diff >= 0 else '-'}{fmt_cp(abs(diff))}"
                right -= self.text(img, (right, y + ROWH / 2), dt, f["small"], DIM, "rm", alpha=al) + S(5)
            right -= self.text(img, (right, y + ROWH / 2), fmt_cp(cp), f["name"], RED if diff > 0 else GREEN, "rm", alpha=al) + S(8)
            name = p.get("name", "?")
            leg = p.get("legion") if self.cfg["show_legion"] else ""
            if leg:
                nm = self.fit(name, f["name"], (right - x) * 0.6)
                x += self.text(img, (x, y + ROWH / 2), nm, f["name"], color, "lm", alpha=al) + S(4)
                self.text(img, (x, y + ROWH / 2), self.fit(f"<{leg}>", f["small"], right - x), f["small"], DIM, "lm", alpha=al)
            else:
                self.text(img, (x, y + ROWH / 2), self.fit(name, f["name"], right - x), f["name"], color, "lm", alpha=al)
            hits.append((0, y, W, y + ROWH, "row", p))
        row(y, players[0], "Death", "death_row", RED); y += ROWH
        row(y, players[1], "Kill" if view["kill_mine"] else "Assist", "kill_row", GREEN if view["kill_mine"] else BLUE); y += ROWH + S(8)
        # inimigos
        d.rectangle((1, y, W - 2, y + S(24)), fill=rgb(BG2) + (af,))
        self.text(img, (PAD, y + S(12)), f"Inimigos por perto: {n_en}" + (f"  ⚠ {err[:30]}" if err else ""), f["title"], FG, "lm")
        y += S(24) + (S(3) if n_list else 0)
        for p in en:
            if p: row(y, p); y += ROWH
        self.hits = hits
        return img

    # ---------------- mouse ----------------
    def hit(self, x, y):
        for x0, y0, x1, y1, kind, data in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1: return kind, data
        return None, None
    def press(self, e):
        self._press = (e.x_root, e.y_root); self._start = tuple(self.pos); self._drag = False
        kind, data = self.hit(e.x, e.y)
        if kind: self.press_fx = (kind, data, time.time()); self.kick()
    def motion_drag(self, e):
        if self.cfg["lock"]: return
        dx, dy = e.x_root - self._press[0], e.y_root - self._press[1]
        if abs(dx) + abs(dy) > 4: self._drag = True
        if self._drag:
            self.pos = [self._start[0] + dx, self._start[1] + dy]; self.redraw(move_only=True)
    def release(self, e):
        if getattr(self, "_drag", False):
            self.cfg["x"], self.cfg["y"] = self.pos; save_cfg(self.cfg); return
        kind, data = self.hit(e.x, e.y)
        if kind == "close": self.quit()
        elif kind == "cfg": self.toggle_cfg()
        elif kind == "update": self.do_update()
        elif kind == "hist": self.set_history(not self.cfg.get("history_mode"))
        elif kind == "row" and data: self.show_details(data, e.x_root, e.y_root)
    def motion(self, e):
        kind, _ = self.hit(e.x, e.y)
        hv = kind if kind in ("close", "cfg", "update") else None
        self.root.config(cursor="hand2" if kind else "")
        if hv != self.hover: self.hover = hv; self._last_key = None; self.update_view()
    def leave(self, e):
        if self.hover: self.hover = None; self._last_key = None; self.update_view()

    # ---------------- janelas extras ----------------
    def toggle_cfg(self):
        if self.cfg_win is not None:
            self.cfg_win.close(); self.cfg_win = None; return
        self.cfg_win = CfgPanel(self)

    def show_details(self, p, x, y):
        if self.pop is not None:
            try: self.pop.destroy()
            except Exception: pass
        me = self.st.self_info or {}; my_cp = me.get("combatPower") or 0
        t = tk.Toplevel(self.root); self.pop = t
        t.overrideredirect(True); t.attributes("-topmost", True); t.configure(bg=BORDER)
        F_S, F_N = ("Segoe UI", 8), ("Segoe UI", 9)
        f = tk.Frame(t, bg=BG, padx=10, pady=8); f.pack(padx=1, pady=1)
        color, cname = CLASSES.get(p.get("class"), (DIM, p.get("class", "?")))
        top = tk.Frame(f, bg=BG); top.pack(fill="x")
        ic = self.icons.get(p.get("class"))
        if ic is not None:
            from PIL import ImageTk
            self._pop_img = ImageTk.PhotoImage(ic); tk.Label(top, image=self._pop_img, bg=BG).pack(side="left")
        tk.Label(top, text=" " + p.get("name", "?"), bg=BG, fg=color, font=("Segoe UI", 11, "bold")).pack(side="left")
        cp = p.get("combatPower", 0) or 0; diff = cp - my_cp
        rows = [("Classe", cname), ("CP", f"{cp:,}".replace(",", ".") + f"  ({'+' if diff >= 0 else '-'}{fmt_cp(abs(diff))} vs você)"),
                ("GS", p.get("gearScore", "?")), ("Nível", p.get("level", "?")), ("Legião", p.get("legion") or "-"),
                ("Grau do Abismo", p.get("abyssGrade", "-")), ("Servidor", p.get("server", "?"))]
        g = tk.Frame(f, bg=BG); g.pack(fill="x", pady=(6, 0))
        for i, (k, v) in enumerate(rows):
            tk.Label(g, text=k, bg=BG, fg=DIM, font=F_S, anchor="w").grid(row=i, column=0, sticky="w", padx=(0, 10))
            tk.Label(g, text=str(v), bg=BG, fg=(RED if diff > 0 else GREEN) if k == "CP" else FG, font=F_N, anchor="w").grid(row=i, column=1, sticky="w")
        tk.Label(f, text="clique para fechar", bg=BG, fg=DIM, font=("Segoe UI", 7)).pack(anchor="e", pady=(6, 0))
        for w in [t, f, top, g] + list(f.winfo_children()) + list(g.winfo_children()) + list(top.winfo_children()):
            w.bind("<Button-1>", lambda e: self._pop_close())
        t.attributes("-alpha", 0.0)
        t.update_idletasks(); round_window(t)
        t0 = time.time()
        def anim():
            if not t.winfo_exists(): return
            p = min(1, (time.time() - t0) / 0.18); e_ = ease_out(p)
            t.attributes("-alpha", 0.97 * e_); t.geometry(f"+{x + 12}+{int(y + 8 + 8 * (1 - e_))}")
            if p < 1: t.after(15, anim)
        anim()
        def fade_out(step=0):
            if not t.winfo_exists(): return
            v = 0.97 * (1 - step / 6)
            if v <= 0: t.destroy(); return
            t.attributes("-alpha", v); t.after(15, lambda: fade_out(step + 1))
        self._pop_close = fade_out
        for w in [t] + list(t.winfo_children()):
            pass
        t.after(10000, fade_out)

    # ---------------- acoes ----------------
    def do_update(self):
        if not self.update or self.update_state == "baixando": return
        tag, url, page = self.update
        if not getattr(sys, "frozen", False) or not url:
            import webbrowser; webbrowser.open(page or f"https://github.com/{REPO}/releases/latest"); return
        self.update_state = "baixando"; self._last_key = None; self.update_view()
        import threading
        self._restart = False
        def run():
            try: apply_update(url, lambda: setattr(self, "_restart", True))
            except Exception:
                self.update_state = "erro"; self._last_key = None
        threading.Thread(target=run, daemon=True).start()
        def wait_restart():          # fecha pelo thread principal (Tk nao aceita chamadas de outras threads)
            if getattr(self, "_restart", False): self.quit(); return
            if self.update_state == "erro": self.update_view(); return
            self.root.after(200, wait_restart)
        self.root.after(200, wait_restart)

    def quit(self):
        self.cfg["x"], self.cfg["y"] = self.pos; save_cfg(self.cfg); self.root.destroy()
    def set_alpha(self, v):
        self.cfg["alpha"] = v / 100; save_cfg(self.cfg); self._last_key = None; self.update_view()
    def set_rows(self, n):
        self.cfg["rows"] = max(1, min(15, int(n))); save_cfg(self.cfg); self._last_key = None; self.update_view()
    def set_flag(self, k, v):
        if k == "history_mode": self.set_history(v); return
        self.cfg[k] = bool(v); save_cfg(self.cfg); self._last_key = None; self.update_view()

    def set_history(self, on):
        """on: recupera a sessao de PvP do historico (igual Quest Log). off: conta desde agora."""
        self.cfg["history_mode"] = bool(on); save_cfg(self.cfg)
        self.st.auto_session = bool(on)
        if on and self.tail.path:
            self.tail.open(self.tail.path, bootstrap=True)
            self.st.auto_session = True
        else:
            self.st.start_session(time.time())
        self._last_key = None; self.update_view()
        if self.cfg_win is not None: self.cfg_win.draw()
    def reset_counters(self):
        self.st.start_session(time.time()); self._last_key = None; self.update_view()

    # ---------------- atualizacao ----------------
    def opening(self):
        p = prog(self.t_open, 0.35)
        return 255 if p is None else int(255 * ease_out(p))

    def redraw(self, move_only=False):
        if self._img is None: return
        w, h = self._img.size
        self.root.geometry(f"{w}x{h}+{self.pos[0]}+{self.pos[1]}")
        push_layered(self.hwnd, self._img, self.pos[0], self.pos[1], self.opening())
        if self.cfg_win is not None and move_only: self.cfg_win.follow()

    def animating(self):
        if prog(self.t_open, 0.35) is not None: return True
        for k, t0 in self.fx.items():
            if prog(t0, 1.2) is not None: return True
        for t0 in self.appear.values():
            if prog(t0, 0.6) is not None: return True
        return bool(self.press_fx and prog(self.press_fx[2], 0.3) is not None)

    def kick(self):
        if not self._looping:
            self._looping = True; self.root.after(0, self.frame)

    def frame(self):
        if self._view is not None:
            try:
                self._img = self.render(self._view); self.redraw()
            except Exception: pass
        if self.animating(): self.root.after(30, self.frame)
        else: self._looping = False

    def update_view(self, err=""):
        st = self.st; me = st.self_info or {}; my_cp = me.get("combatPower")
        rows = int(self.cfg["rows"])
        en = st.nearby_enemies()
        lk, k = st.last_killer, st.last_kill
        players = [lk[0] if lk else None, k[0] if k else None] + [en[i] if i < len(en) else None for i in range(rows)]
        if self.st.session_start is None:          # app acabou de abrir (ou novo log): comeca a contar agora
            self.st.start_session(time.time())
        el = int(time.time() - self.st.session_start)
        ap, rk, kin = self.st.gains(AP_ITEM)
        key = (bool(self.update), self.update_state, ap, rk, my_cp, st.kills, st.deaths, st.assists, el, len(en), err, self.hover,
               tuple((p.get("id"), p.get("combatPower"), p.get("name")) if p else None for p in players),
               bool(k and not k[2]), self.cfg["alpha"], self.cfg["show_diff"], self.cfg["show_legion"], rows)
        # dispara os efeitos quando algo muda
        now = time.time(); cur = (st.kills, st.deaths, st.assists, lk and lk[1], k and k[1])
        if self._prev is not None:
            if cur[0] > self._prev[0]: self.fx["kills"] = now
            if cur[1] > self._prev[1]: self.fx["deaths"] = now
            if cur[2] > self._prev[2]: self.fx["assists"] = now
            if cur[3] != self._prev[3]: self.fx["death_row"] = now
            if cur[4] != self._prev[4]: self.fx["kill_row"] = now
        self._prev = cur
        ids = {p.get("id") for p in en}
        for i_ in ids - self._seen: self.appear[i_] = now
        self._seen = ids
        if key == self._last_key and not self.animating(): return
        self._last_key = key
        self._view = {"me": me, "my_cp": my_cp, "players": players, "n_en": len(en), "err": err,
                      "el": el, "kill_mine": (not k) or k[2], "ap": ap, "rk": rk}
        self._img = self.render(self._view); self.redraw()
        if self.animating(): self.kick()

    def tick(self):
        err = ""
        try: self.tail.poll()
        except Exception as ex: err = str(ex)
        try: self.update_view(err)
        except Exception as ex:
            try: self._last_key = None; self.update_view(str(ex))
            except Exception: pass
        self.root.after(1000, self.tick)

TOGGLES = (("history_mode", "Histórico da sessão PvP"), ("show_diff", "Diferença de CP"),
           ("show_legion", "Mostrar legião"), ("lock", "Travar posição"))

class CfgPanel:
    """Painel de configuracoes desenhado com o mesmo visual do overlay."""
    def __init__(self, app):
        self.app = app; S = app.S; self.S = S
        self.win = tk.Toplevel(app.root); w = self.win
        w.overrideredirect(True); w.attributes("-topmost", True); w.configure(bg="black")
        w.geometry("10x10+0+0"); w.update_idletasks()
        self.hwnd = int(w.wm_frame(), 16)
        ex = user32.GetWindowLongW(self.hwnd, -20); user32.SetWindowLongW(self.hwnd, -20, ex | 0x80000 | 0x80)
        self.f = {"h": font(S(12), True), "l": font(S(10)), "v": font(S(10), True), "b": font(S(13), sym=True)}
        self.hits = []; self.hover = None; self.drag_slider = False
        self.t_open = time.time(); self.t_close = None; self.tog = {}; self.press_k = None; self._loop = False
        for ev, fn in (("<ButtonPress-1>", self.press), ("<B1-Motion>", self.motion_drag),
                       ("<ButtonRelease-1>", self.release), ("<Motion>", self.motion), ("<Leave>", self.leave)):
            w.bind(ev, fn)
        self.kick()

    def busy(self):
        if prog(self.t_open, 0.22) is not None or self.t_close is not None: return True
        if self.press_k and prog(self.press_k[1], 0.35) is not None: return True
        return any(prog(t0, 0.18) is not None for t0 in self.tog.values())

    def kick(self):
        if not self._loop: self._loop = True; self.win.after(0, self.loop)

    def loop(self):
        try: self.draw()
        except Exception: pass
        if self.t_close is not None and time.time() - self.t_close >= 0.15:
            self._loop = False
            try: self.win.destroy()
            except Exception: pass
            return
        if self.busy(): self.win.after(16, self.loop)
        else: self._loop = False

    def close(self):
        if self.t_close is None: self.t_close = time.time(); self.kick()

    def follow(self):
        self.draw()

    def draw(self):
        a = self.app; S = self.S; f = self.f; cfg = a.cfg
        W = S(230); PAD = S(12); H = S(30) + S(46) + S(30) + len(TOGGLES) * S(28) + S(44) + S(6)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0)); d = ImageDraw.Draw(img)
        d.rounded_rectangle((0, 0, W - 1, H - 1), S(10), fill=rgb(BG) + (245,), outline=rgb(BORDER) + (255,))
        d.rounded_rectangle((1, 1, W - 2, S(30)), S(10), fill=rgb(BG2) + (255,)); d.rectangle((1, S(18), W - 2, S(30)), fill=rgb(BG2) + (255,))
        T = a.text; hits = []
        T(img, (PAD, S(15)), "Configurações", f["h"], ACCENT, "lm")
        cx = W - S(16)
        T(img, (cx, S(15)), "✕", f["b"], RED if self.hover == "close" else DIM, "mm")
        hits.append((cx - S(11), S(3), cx + S(11), S(27), "close"))
        # opacidade
        y = S(38)
        T(img, (PAD, y + S(8)), "Opacidade do fundo", f["l"], DIM, "lm")
        T(img, (W - PAD, y + S(8)), f"{int(round(cfg['alpha'] * 100))}%", f["v"], FG, "rm")
        ty = y + S(28); x0, x1 = PAD + S(4), W - PAD - S(4)
        d.rounded_rectangle((x0, ty - S(2), x1, ty + S(2)), S(2), fill=rgb(BOX) + (255,))
        kx = x0 + (x1 - x0) * cfg["alpha"]
        d.rounded_rectangle((x0, ty - S(2), kx, ty + S(2)), S(2), fill=rgb(ACCENT) + (255,))
        r = S(7) if self.hover != "slider" and not self.drag_slider else S(8)
        d.ellipse((kx - r, ty - r, kx + r, ty + r), fill=(245, 245, 250, 255), outline=rgb(ACCENT) + (255,), width=S(2))
        hits.append((x0 - S(8), ty - S(10), x1 + S(8), ty + S(10), "slider"))
        self.track = (x0, x1)
        # linhas
        y = S(84)
        T(img, (PAD, y + S(13)), "Linhas de inimigos", f["l"], DIM, "lm")
        bx = W - PAD - S(22)
        for kind, sym, bxx in (("plus", "+", bx), ("minus", "−", bx - S(58))):
            col = ACCENT if self.hover == kind else BOX
            if self.press_k and self.press_k[0] == kind and prog(self.press_k[1], 0.25) is not None: col = "#f2d38a"
            d.rounded_rectangle((bxx, y + S(3), bxx + S(22), y + S(23)), S(6), fill=rgb(col) + (255,))
            T(img, (bxx + S(11), y + S(13)), sym, f["v"], FG, "mm", shadow=False)
            hits.append((bxx, y + S(3), bxx + S(22), y + S(23), kind))
        T(img, (bx - S(25), y + S(13)), str(int(cfg["rows"])), f["v"], FG, "mm")
        # toggles
        y = S(114)
        for key, label in TOGGLES:
            T(img, (PAD, y + S(14)), label, f["l"], FG, "lm")
            on = bool(cfg.get(key)); sw, sh = S(34), S(18); sx = W - PAD - sw; sy = y + S(5)
            t_ = prog(self.tog.get(key), 0.18); e_ = ease_out(t_) if t_ is not None else 1
            pos_on = e_ if on else 1 - e_
            fillc = mix(rgb(BOX), rgb(ACCENT), pos_on)
            d.rounded_rectangle((sx, sy, sx + sw, sy + sh), sh // 2, fill=fillc + (255,),
                                outline=rgb(ACCENT if self.hover == "t:" + key else BORDER) + (255,))
            kr = sh // 2 - S(3); kcx = sx + sh // 2 + (sw - sh) * pos_on
            d.ellipse((kcx - kr, sy + sh // 2 - kr, kcx + kr, sy + sh // 2 + kr), fill=(245, 245, 250, 255))
            hits.append((0, y, W, y + S(28), "t:" + key))
            y += S(28)
        # botao
        y += S(8)
        hv = self.hover == "reset"
        rp = prog(self.press_k[1], 0.35) if (self.press_k and self.press_k[0] == "reset") else None
        rf = mix(rgb(ACCENT), rgb(BOX), ease_out(rp)) if rp is not None else rgb(BOX)
        d.rounded_rectangle((PAD, y, W - PAD, y + S(28)), S(8), fill=rf + (255,), outline=rgb(ACCENT if hv else BORDER) + (255,))
        T(img, (W / 2, y + S(14)), "Zerar contadores", f["v"], ACCENT if hv else FG, "mm", shadow=False)
        hits.append((PAD, y, W - PAD, y + S(28), "reset"))
        self.hits = hits
        ow = a._img.width if a._img else S(250)
        op = 1.0; dx = 0
        p = prog(self.t_open, 0.22)
        if p is not None: e_ = ease_out(p); op = e_; dx = int(-S(12) * (1 - e_))
        if self.t_close is not None:
            q = min(1, (time.time() - self.t_close) / 0.15); op = 1 - q; dx = int(-S(8) * q)
        x, yy = a.pos[0] + ow + S(6) + dx, a.pos[1]
        self.win.geometry(f"{W}x{H}+{x}+{yy}")
        push_layered(self.hwnd, img, x, yy, int(255 * op))

    def hit(self, x, y):
        for x0, y0, x1, y1, k in self.hits:
            if x0 <= x <= x1 and y0 <= y <= y1: return k
        return None
    def set_from_x(self, x):
        x0, x1 = self.track
        v = min(1.0, max(0.0, (x - x0) / (x1 - x0)))
        self.app.cfg["alpha"] = round(v, 2); self.app._last_key = None; self.app.update_view()
    def press(self, e):
        k = self.hit(e.x, e.y)
        if k: self.press_k = (k, time.time()); self.kick()
        if k == "slider": self.drag_slider = True; self.set_from_x(e.x); self.draw()
    def motion_drag(self, e):
        if self.drag_slider: self.set_from_x(e.x); self.draw()
    def release(self, e):
        a = self.app
        if self.drag_slider:
            self.drag_slider = False; save_cfg(a.cfg); self.draw(); return
        k = self.hit(e.x, e.y)
        if k == "close": a.toggle_cfg(); return
        if k == "plus": a.set_rows(a.cfg["rows"] + 1)
        elif k == "minus": a.set_rows(a.cfg["rows"] - 1)
        elif k == "reset": a.reset_counters()
        elif k and k.startswith("t:"):
            key = k[2:]; self.tog[key] = time.time(); a.set_flag(key, not a.cfg.get(key)); self.kick()
        self.draw()
    def motion(self, e):
        k = self.hit(e.x, e.y)
        self.win.config(cursor="hand2" if k else "")
        if k != self.hover: self.hover = k; self.draw()
    def leave(self, e):
        if self.hover: self.hover = None; self.draw()

if __name__ == "__main__":
    if not os.path.isdir(LOG_DIR):
        print("Pasta do Quest Log nao encontrada:", LOG_DIR); input(); sys.exit(1)
    App().root.mainloop()
