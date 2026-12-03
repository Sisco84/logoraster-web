"""NC Studio: professional G-code editor with a live, embedded LogoRaster simulator."""
from __future__ import annotations

import os
import json
import os
import queue
import re
import tempfile
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from gcode_simulator import GCodeSimulationWindow, parse_gcode_text
from nc_analysis import analyze_nc_source


BG = "#0B121C"
PANEL = "#111B28"
PANEL_2 = "#172536"
LINE = "#293A4E"
TEXT = "#DCE7F2"
MUTED = "#8397AC"
CYAN = "#22D3CE"

STARTER_NC = """; LogoRaster · NC Studio
; Plantilla de prueba. Verifica siempre el cero, las alturas y la herramienta.
G21 G90 G17 G94
G54
G0 Z10.000
G0 X0.000 Y0.000
S10000 M3
G1 Z-0.500 F300
G1 X20.000 Y0.000 F1000
G1 X20.000 Y20.000
G1 X0.000 Y20.000
G1 X0.000 Y0.000
G0 Z10.000
M5
M30
"""

COMPLETIONS = [
    ("G0", "Movimiento rápido"), ("G1", "Interpolación lineal"),
    ("G2", "Arco horario · no simulado exactamente"), ("G3", "Arco antihorario · no simulado exactamente"),
    ("G17", "Plano XY"), ("G18", "Plano XZ"), ("G19", "Plano YZ"),
    ("G20", "Unidades en pulgadas"), ("G21", "Unidades en milímetros"),
    ("G40", "Cancelar compensación de radio"), ("G49", "Cancelar longitud de herramienta"),
    ("G53", "Coordenadas máquina"), ("G54", "Sistema de coordenadas de trabajo 1"),
    ("G90", "Programación absoluta"), ("G91", "Programación incremental"),
    ("G92", "Establecer origen de coordenadas"), ("G94", "Avance por minuto"),
    ("M0", "Parada obligatoria"), ("M1", "Parada opcional"), ("M2", "Fin de programa"),
    ("M3", "Husillo horario"), ("M4", "Husillo antihorario"), ("M5", "Parar husillo"),
    ("M6", "Cambio de herramienta"), ("M8", "Refrigerante activado"),
    ("M9", "Refrigerante desactivado"), ("M30", "Fin y reinicio de programa"),
    ("X", "Coordenada X"), ("Y", "Coordenada Y"), ("Z", "Coordenada Z"),
    ("F", "Velocidad de avance"), ("S", "Velocidad del husillo"),
]


_SYNTAX_TOKEN_RE = re.compile(
    r"(?P<comment>;[^\n]*|\([^)]*\))|"
    r"(?P<gcode>\bG\s*\d+(?:\.\d+)?\b)|"
    r"(?P<mcode>\bM\s*\d+(?:\.\d+)?\b)|"
    r"(?P<axis>\b(?:X|Y|Z|A|B|C|U|V|W)\s*[-+]?(?:\d+(?:\.\d*)?|\.\d+))|"
    r"(?P<parameter>\b(?:F|S|I|J|K|R|P|Q|T|N)\s*[-+]?(?:\d+(?:\.\d*)?|\.\d+))",
    re.IGNORECASE,
)


def syntax_spans(source: str):
    """Return syntax spans in one linear scan; comment contents are opaque.

    The previous highlighter ran a separate regex per token and searched every
    comment range for every match. On large NC files that became quadratic and
    opening a long program could take seconds or minutes.
    """
    spans = []
    for match in _SYNTAX_TOKEN_RE.finditer(source):
        tag = match.lastgroup
        if tag:
            spans.append((tag, match.start(), match.end()))
    return spans


NAV_KEYS = {"Up", "Down", "Prior", "Next", "Home", "End"}
ANALYSIS_MAX_CHARS = 1_500_000      # por encima, el análisis didáctico se pide con «Validar»


def _prefs_path():
    base = Path(os.environ.get("APPDATA") or (Path.home() / ".config"))
    return base / "LogoRaster" / "ncstudio.json"


class NCStudioFrame(tk.Frame):
    """Split code editor / actual LogoRaster simulator workspace."""

    def __init__(self, master, *, initial_path=None, tool_settings=None, on_file_changed=None,
                 on_status=None):
        super().__init__(master, bg=BG, bd=0, highlightthickness=0)
        self.master = master
        self.tool_settings = dict(tool_settings or {})
        self.on_file_changed = on_file_changed
        self.on_status = on_status
        self.current_path: str | None = None
        self._loading = False
        self._syntax_after = None
        self._highlight_scroll_after = None
        self._preview_after = None
        self._line_after = None
        self._active_line = None           # playback_line (lo controla solo la reproducción)
        self.caret_line = 1                # línea del cursor de edición
        self.selected_line = None          # línea elegida para inspeccionar (clic o navegación)
        self._loaded_source = None         # texto que tiene cargado el simulador
        self._find_window = None
        self._find_replace_visible = False
        self._find_var = tk.StringVar(value="")
        self._replace_var = tk.StringVar(value="")
        self._completion_window = None
        self._completion_items = []
        self._completion_start = None
        self._destroyed = False
        self._text_dirty = False
        self._pending_preview = False
        self._preview_generation = 0
        self._preview_ready_after = None
        self._parse_queue = queue.Queue()
        self._parse_thread = None
        self._queued_parse = None
        # File I/O is also kept off the Tk thread. Parsing alone was asynchronous
        # in V8.3, but reading a very large external NC still blocked the window.
        self._file_queue = queue.Queue()
        self._file_thread = None
        self._file_poll_after = None
        self._file_load_generation = 0
        self._pending_parsed = None
        self._parse_poll_after = None
        self._sim_wait_after = None
        self._last_parsed_source = None
        self._last_parsed_program = None
        self._last_analysis_source = None
        self._last_analysis = None
        self._pending_validation = False
        self._diagnostic_line_numbers = []
        self._manual_tool_settings = None
        self._last_source = ""
        self._last_valid_source = ""
        self._temp = tempfile.NamedTemporaryFile(prefix="LogoRaster_NCStudio_", suffix=".nc",
                                                 delete=False, mode="w", encoding="utf-8")
        self._temp.write(STARTER_NC)
        self._temp.close()

        try:
            prefs = json.loads(_prefs_path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            prefs = {}
        self.inspector_visible = tk.BooleanVar(value=bool(prefs.get("inspector", True)))
        self.inspector_follow_var = tk.BooleanVar(value=False)   # seguimiento educativo: solo si se pide
        self._build()
        if initial_path and Path(initial_path).is_file():
            try:
                self._load_file(initial_path)
            except OSError as exc:
                self._set_status(f"No se pudo abrir el último NC: {exc}", error=True)
                self._set_text(STARTER_NC)
        else:
            self._set_text(STARTER_NC)

        self._create_simulator()
        self._last_source = self.get_text()
        self._schedule_preview(120)

    # ------------------------------- UI
    def _build(self):
        toolbar = tk.Frame(self, bg=PANEL, height=48)
        toolbar.pack(fill="x")
        toolbar.pack_propagate(False)
        tk.Label(toolbar, text="NC STUDIO", bg=PANEL, fg=TEXT,
                 font=("Segoe UI Semibold", 11)).pack(side="left", padx=(14, 8))
        tk.Label(toolbar, text="EDITOR CNC · G-CODE", bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8)).pack(side="left", padx=(0, 14))
        self._toolbar_button(toolbar, "Abrir .NC", self.open_file, side="left")
        self._toolbar_button(toolbar, "Guardar", self.save_file, accent=True, side="left")
        self._toolbar_button(toolbar, "Guardar como", self.save_as, side="left")
        self._toolbar_button(toolbar, "Buscar", self.show_find, side="left")
        self._toolbar_button(toolbar, "Validar", self.validate_program, side="left")
        self._toolbar_button(toolbar, "Bloque", self.configure_stock, side="left")
        self._toolbar_button(toolbar, "V-Bit", self.configure_vbit, side="left")
        self.file_label = tk.Label(toolbar, text="Sin guardar · plantilla.nc", bg=PANEL, fg=CYAN,
                                   font=("Consolas", 9), anchor="w")
        self.file_label.pack(side="left", fill="x", expand=True, padx=8)

        split = ttk.Panedwindow(self, orient="horizontal")
        split.pack(fill="both", expand=True, padx=7, pady=7)
        editor_panel = tk.Frame(split, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        preview_panel = tk.Frame(split, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        split.add(editor_panel, weight=4)
        split.add(preview_panel, weight=6)
        self.split = split

        editor_head = tk.Frame(editor_panel, bg=PANEL_2, height=35)
        editor_head.pack(fill="x")
        editor_head.pack_propagate(False)
        tk.Label(editor_head, text="▤  PROGRAMA NC", bg=PANEL_2, fg=TEXT,
                 font=("Segoe UI Semibold", 9)).pack(side="left", padx=12)
        self.editor_meta = tk.Label(editor_head, text="0 líneas", bg=PANEL_2, fg=MUTED,
                                    font=("Consolas", 8))
        self.editor_meta.pack(side="right", padx=12)
        self.auto_follow_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(editor_head, text="Seguir simulación", variable=self.auto_follow_var,
                        style="NC.TCheckbutton").pack(side="right", padx=(4, 10))

        editor_body = tk.Frame(editor_panel, bg=BG)
        editor_body.pack(fill="both", expand=True)
        self.gutter = tk.Canvas(editor_body, width=52, bg="#0E1824", highlightthickness=0, bd=0)
        self.gutter.pack(side="left", fill="y")
        self.code = tk.Text(editor_body, wrap="none", undo=True, autoseparators=True, maxundo=-1,
                            bg=BG, fg=TEXT, insertbackground="#FFFFFF", selectbackground="#25465D",
                            selectforeground="#FFFFFF", relief="flat", bd=0, padx=10, pady=9,
                            font=("Consolas", 10), spacing1=1, spacing3=1,
                            tabs=("4c",), exportselection=False)
        ybar = ttk.Scrollbar(editor_body, orient="vertical", command=self._scroll_editor)
        xbar = ttk.Scrollbar(editor_panel, orient="horizontal", command=self.code.xview)
        self.code.configure(yscrollcommand=self._on_yview, xscrollcommand=xbar.set)
        self.code.pack(side="left", fill="both", expand=True)
        ybar.pack(side="right", fill="y")
        xbar.pack(side="bottom", fill="x")
        self.ybar = ybar
        self._build_learning_panel(editor_panel)
        self.code.tag_configure("comment", foreground="#70B98A")
        self.code.tag_configure("gcode", foreground="#69C7FF", font=("Consolas", 10, "bold"))
        self.code.tag_configure("mcode", foreground="#C69BFF", font=("Consolas", 10, "bold"))
        self.code.tag_configure("axis", foreground="#F2B66D")
        self.code.tag_configure("parameter", foreground="#62D7D1")
        self.code.tag_configure("active_line", background="#1D3445")
        self.code.tag_configure("search_hit", background="#795D22", foreground="#FFFFFF")
        self.code.tag_raise("active_line")
        self.code.bind("<<Modified>>", self._on_modified)
        self.code.bind("<KeyRelease>", self._on_key_release)
        self.code.bind("<ButtonRelease-1>", self._on_click_release)
        self.code.bind("<MouseWheel>", self._on_editor_wheel)
        self.gutter.bind("<Button-1>", self._on_gutter_click)
        self.code.bind("<Control-o>", self._shortcut_open)
        self.code.bind("<Control-s>", self._shortcut_save)
        self.code.bind("<Control-Shift-S>", self._shortcut_save_as)
        self.code.bind("<Control-f>", lambda _e: (self.show_find(), "break")[1])
        self.code.bind("<Control-h>", lambda _e: (self.show_find(replace=True), "break")[1])
        self.code.bind("<Control-space>", lambda _e: (self.show_completion(), "break")[1])
        self.code.bind("<Control-Return>", lambda _e: (self.validate_program(), "break")[1])
        self.code.bind("<Tab>", self._insert_tab)
        self.code.bind("<Shift-Tab>", self._remove_indent)
        style = ttk.Style(self)
        try:
            if "clam" in style.theme_names():
                style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("NC.TNotebook", background=BG, borderwidth=0, tabmargins=(2, 2, 2, 0))
        style.configure("NC.TNotebook.Tab", padding=(10, 5), font=("Segoe UI Semibold", 8),
                        background=PANEL_2, foreground=MUTED, borderwidth=0)
        style.map("NC.TNotebook.Tab", background=[("selected", "#1C3A4B")],
                  foreground=[("selected", TEXT)])
        style.configure("NC.TCheckbutton", background=PANEL_2, foreground=MUTED,
                        font=("Segoe UI", 8))
        style.map("NC.TCheckbutton", background=[("active", PANEL_2)],
                  foreground=[("selected", CYAN), ("!selected", MUTED)])
        preview_head = tk.Frame(preview_panel, bg=PANEL_2, height=35)
        preview_head.pack(fill="x")
        preview_head.pack_propagate(False)
        tk.Label(preview_head, text="◈  SIMULACIÓN SINCRONIZADA", bg=PANEL_2, fg=TEXT,
                 font=("Segoe UI Semibold", 9)).pack(side="left", padx=12)
        self.preview_state = tk.Label(preview_head, text="ESPERANDO NC", bg=PANEL_2, fg=MUTED,
                                      font=("Consolas", 8))
        self.preview_state.pack(side="right", padx=12)
        self.preview_host = tk.Frame(preview_panel, bg="#111923")
        self.preview_host.pack(fill="both", expand=True)

        status = tk.Frame(self, bg=PANEL, height=30)
        status.pack(fill="x")
        status.pack_propagate(False)
        self.status_label = tk.Label(status, text="Listo · G21/G20 y G90/G91 reconocidos · Arcos/ciclos se avisan si no se simulan.",
                                     bg=PANEL, fg=MUTED, font=("Segoe UI", 8), anchor="w")
        self.status_label.pack(side="left", fill="x", expand=True, padx=12)
        self.line_label = tk.Label(status, text="LÍN 1  ·  COL 1", bg=PANEL, fg=CYAN,
                                   font=("Consolas", 8))
        self.line_label.pack(side="right", padx=12)

    def _build_learning_panel(self, parent):
        """Compact teaching/diagnostic panel below the editor."""
        holder = tk.Frame(parent, bg=PANEL)
        holder.pack(side="bottom", fill="x", padx=5, pady=(0, 5))
        self.learning_holder = holder
        head = tk.Frame(holder, bg=PANEL_2, height=26)
        head.pack(fill="x")
        head.pack_propagate(False)
        self.inspector_toggle_btn = tk.Label(head, text="", bg=PANEL_2, fg=CYAN, font=("Segoe UI Semibold", 8),
                                             cursor="hand2")
        self.inspector_toggle_btn.pack(side="left", padx=10)
        self.inspector_toggle_btn.bind("<Button-1>", lambda _e: self.toggle_inspector())
        ttk.Checkbutton(head, text="Mostrar el bloque en ejecución", variable=self.inspector_follow_var,
                        style="NC.TCheckbutton").pack(side="right", padx=8)
        panel = ttk.Notebook(holder, height=142, style="NC.TNotebook")
        self.learning_panel = panel
        if self.inspector_visible.get():
            panel.pack(fill="x")
        self._refresh_inspector_toggle()

        line_page = tk.Frame(panel, bg=PANEL, padx=10, pady=6)
        panel.add(line_page, text="INSPECTOR CNC")
        self.inspector_title = tk.Label(line_page, text="LÍNEA 1 · ESPERANDO ANÁLISIS",
            bg=PANEL, fg=CYAN, font=("Consolas", 9, "bold"), anchor="w")
        self.inspector_title.pack(fill="x")
        self.inspector_explanation = tk.Label(line_page,
            text="Selecciona una instrucción o inicia la simulación para conocer qué hace cada bloque.",
            bg=PANEL, fg=TEXT, font=("Segoe UI", 9), justify="left", anchor="nw", wraplength=560)
        self.inspector_explanation.pack(fill="x", pady=(4, 5))
        self.inspector_modal = tk.Label(line_page, text="Estados modales: —", bg=PANEL_2,
            fg=MUTED, font=("Consolas", 8), justify="left", anchor="w", padx=7, pady=5,
            wraplength=680)
        self.inspector_modal.pack(fill="x")

        diagnostics_page = tk.Frame(panel, bg=PANEL, padx=6, pady=5)
        panel.add(diagnostics_page, text="AVISOS Y ERRORES")
        self.diagnostics_list = tk.Listbox(diagnostics_page, bg=BG, fg=TEXT,
            selectbackground="#25465D", selectforeground="#FFFFFF", relief="flat",
            highlightthickness=0, font=("Segoe UI", 8), activestyle="none", height=5)
        diag_scroll = ttk.Scrollbar(diagnostics_page, orient="vertical", command=self.diagnostics_list.yview)
        self.diagnostics_list.configure(yscrollcommand=diag_scroll.set)
        self.diagnostics_list.pack(side="left", fill="both", expand=True)
        diag_scroll.pack(side="right", fill="y")
        self.diagnostics_list.bind("<Double-Button-1>", self._jump_to_diagnostic)
        self.diagnostics_list.bind("<Return>", self._jump_to_diagnostic)

        stats_page = tk.Frame(panel, bg=PANEL, padx=10, pady=8)
        panel.add(stats_page, text="ESTADÍSTICAS")
        self.stats_label = tk.Label(stats_page,
            text="Las estadísticas aparecerán al interpretar el programa.",
            bg=PANEL, fg=TEXT, font=("Consolas", 8), justify="left", anchor="nw")
        self.stats_label.pack(fill="both", expand=True)

    def _refresh_inspector_toggle(self):
        self.inspector_toggle_btn.configure(
            text=("▾  INSPECTOR CNC · visible" if self.inspector_visible.get() else "▸  INSPECTOR CNC · oculto"))

    def toggle_inspector(self):
        """Muestra u oculta el Inspector. Oculto no cuesta nada: no se analiza el programa."""
        self.inspector_visible.set(not self.inspector_visible.get())
        if self.inspector_visible.get():
            self.learning_panel.pack(fill="x")
            if self._last_analysis_source != self.get_text():
                self._schedule_preview(0)          # análisis bajo demanda, con caché por versión del texto
            else:
                self._update_inspector()
        else:
            self.learning_panel.pack_forget()
        self._refresh_inspector_toggle()
        try:
            path = _prefs_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"inspector": bool(self.inspector_visible.get())}), encoding="utf-8")
        except OSError:
            pass

    def _analysis_wanted(self):
        if self._pending_validation:
            return True
        return self.inspector_visible.get() and len(self.get_text()) <= ANALYSIS_MAX_CHARS

    def _format_modal_state(self, state):
        """Compact two-line modal strip; '?' marks values not declared in the NC."""
        def compact(value, fallback):
            value = str(value or "")
            if value.startswith("Sin declarar"):
                return fallback + "?"
            if "provisional" in value.lower():
                return value.split(" ", 1)[0] + "?"
            return value

        units = compact(state.get("units"), "mm")
        distance = compact(state.get("distance_mode"), "G90")
        plane = compact(state.get("plane"), "G17")
        motion = compact(state.get("motion"), "G0")
        feed_mode = compact(state.get("feed_mode"), "G94")
        feed = state.get("feed_mm_min")
        rpm = state.get("spindle_rpm")
        tool = state.get("tool_number")
        feed_text = f"F{float(feed):g} mm/min" if feed is not None else "F—"
        rpm_text = f"S{float(rpm):g} rpm" if rpm is not None else "S—"
        tool_text = f"T{tool}" if tool is not None else "T—"
        spindle = str(state.get("spindle", "?"))
        spindle = ("?" if "supuesto" in spindle.lower() or spindle == "Sin declarar"
                   else spindle.split("(")[-1].rstrip(")") if "(" in spindle else spindle)
        coolant = str(state.get("coolant", "?"))
        coolant = ("?" if "supuesto" in coolant.lower() or coolant == "Sin declarar"
                   else coolant)
        wcs = compact(state.get("work_offset"), "G54")
        return (f"UNID {units}  ·  COORD {distance}  ·  PLANO {plane}  ·  MOV {motion}  ·  {feed_mode}\n"
                f"{feed_text}  ·  {rpm_text}  ·  HUSILLO {spindle}  ·  REFRIG. {coolant}  ·  {wcs}  ·  {tool_text}")

    def _update_inspector(self, line_no=None):
        if not self.inspector_visible.get():
            return
        analysis = self._last_analysis
        if analysis is None:
            self.inspector_title.configure(text="INSPECTOR · sin análisis todavía")
            self.inspector_explanation.configure(text="Pulsa Validar (Ctrl+Intro) para analizar el programa.")
            return
        if line_no is None:
            line_no = self.selected_line or self.caret_line
        line_no = max(1, min(int(line_no), len(analysis.lines)))
        insight = analysis.lines[line_no - 1]
        code_preview = insight.source.strip() or "(línea vacía)"
        if len(code_preview) > 110:
            code_preview = code_preview[:107] + "…"
        self.inspector_title.configure(text=f"LÍNEA {line_no}  ·  {code_preview}")
        self.inspector_explanation.configure(text=insight.explanation)
        self.inspector_modal.configure(text=self._format_modal_state(insight.state))

    def _render_analysis(self, analysis):
        self._last_analysis = analysis
        self._last_analysis_source = self.get_text()
        self.diagnostics_list.delete(0, "end")
        self._diagnostic_line_numbers = []
        for line_no, severity, message in analysis.diagnostics:
            prefix = "PELIGRO" if severity == "peligro" else "AVISO"
            self.diagnostics_list.insert("end", f"{prefix} · L{line_no}: {message}")
            self._diagnostic_line_numbers.append(line_no)
        if self._last_parsed_program is not None:
            for warning in self._last_parsed_program.warnings:
                # Preserve parser warnings that are global or concern geometry unsupported here.
                if not any(warning in item for item in self.diagnostics_list.get(0, "end")):
                    self.diagnostics_list.insert("end", f"AVISO · PROGRAMA: {warning}")
                    self._diagnostic_line_numbers.append(1)
        stats = analysis.stats
        minutes = float(stats.get("estimated_seconds", 0.0)) / 60.0
        bbox = (f"X {float(stats['min_x']):.2f}…{float(stats['max_x']):.2f} mm · "
                f"Y {float(stats['min_y']):.2f}…{float(stats['max_y']):.2f} mm")
        self.stats_label.configure(text=(
            f"Líneas: {stats['line_count']:,}    Bloques G0: {stats['g0_count']:,}    "
            f"Bloques G1: {stats['g1_count']:,}    Arcos G2/G3: {stats['g2_g3_count']:,}\n"
            f"Rápidos: {float(stats['rapid_distance_mm']):.1f} mm    "
            f"Avances G1: {float(stats['cut_distance_mm']):.1f} mm\n"
            f"Profundidad Z máx. detectada: {float(stats['max_depth_mm']):.3f} mm    "
            f"Tiempo lineal orientativo: {minutes:.2f} min\n{bbox}\n"
            f"Avisos: {stats['diagnostic_count']} (peligros: {stats['danger_count']})"))
        self._update_inspector()

    def _jump_to_diagnostic(self, _event=None):
        selection = self.diagnostics_list.curselection()
        if not selection:
            return "break"
        index = int(selection[0])
        if index >= len(self._diagnostic_line_numbers):
            return "break"
        line_no = self._diagnostic_line_numbers[index]
        self.code.mark_set("insert", f"{line_no}.0")
        self.code.see(f"{line_no}.0")
        self.code.focus_set()
        self._update_inspector(line_no)
        self._seek_selected_line()
        return "break"

    def _auto_scroll_to_line(self, line_no):
        """Follow playback while active; leave the editor free when paused."""
        if not getattr(self, "auto_follow_var", None) or not self.auto_follow_var.get():
            return
        simulator = getattr(self, "simulator", None)
        if simulator is None or not (getattr(simulator, "path_playing", False) or
                                     getattr(simulator, "stock_playing", False)):
            return
        try:
            height = max(1, self.code.winfo_height())
            info = self.code.dlineinfo(f"{line_no}.0")
            # Keep a generous visual margin; do not scroll every single block.
            if info is not None and 24 <= info[1] <= height - 38:
                return
            total = max(1, int(self.code.index("end-1c").split(".")[0]))
            visible_lines = max(5, int(height / 18))
            top_line = max(1, int(line_no) - int(visible_lines * 0.45))
            fraction = min(1.0, max(0.0, (top_line - 1) / total))
            self.code.yview_moveto(fraction)
            self._schedule_visible_highlight()
        except (tk.TclError, ValueError):
            pass

    def configure_stock(self):
        if not hasattr(self, "simulator"):
            return
        try:
            self.simulator.configure_stock_blank()
        except Exception as exc:
            messagebox.showerror("NC Studio · Bloque", str(exc), parent=self)

    def configure_vbit(self):
        if not hasattr(self, "simulator"):
            return
        if self.simulator.sim_thread and self.simulator.sim_thread.is_alive():
            messagebox.showinfo("NC Studio · Herramienta", "Espera a que termine el cálculo 3D antes de cambiar la herramienta.", parent=self)
            return
        win = tk.Toplevel(self)
        win.title("NC Studio · Herramienta V-bit")
        win.configure(bg=PANEL)
        win.transient(self.winfo_toplevel())
        win.resizable(False, False)
        body = tk.Frame(win, bg=PANEL, padx=16, pady=14)
        body.pack(fill="both", expand=True)
        tool = dict(self.simulator.tool)
        tk.Label(body, text="GEOMETRÍA DE LA HERRAMIENTA V", bg=PANEL, fg=TEXT,
                 font=("Segoe UI Semibold", 10)).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 5))
        tk.Label(body, text=self.simulator.metadata_status, bg=PANEL, fg=MUTED,
                 font=("Segoe UI", 8), wraplength=390, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(0, 9))
        fields = (("Ángulo V (°)", "angle"), ("Diámetro máximo (mm)", "diameter"),
                  ("Diámetro de punta (mm)", "tip_diameter"), ("Longitud de corte (mm)", "cut_length"),
                  ("Longitud total (mm)", "total_length"), ("Diámetro de mango (mm)", "shank_diameter"))
        variables = {}
        for row, (label, key) in enumerate(fields, 2):
            tk.Label(body, text=label, bg=PANEL, fg=MUTED, font=("Segoe UI", 8)).grid(row=row, column=0, sticky="w", pady=3, padx=(0, 18))
            value = tool.get(key)
            variable = tk.StringVar(value="" if value is None else f"{float(value):g}")
            variables[key] = variable
            tk.Entry(body, textvariable=variable, width=17, bg=BG, fg=TEXT,
                     insertbackground="#FFFFFF", relief="flat", font=("Consolas", 9)).grid(row=row, column=1, sticky="ew", pady=3, ipady=3)
        use_manual = tk.BooleanVar(value=self._manual_tool_settings is not None)
        tk.Checkbutton(body, text="Usar estos valores manualmente e ignorar LR_META de este NC",
            variable=use_manual, bg=PANEL, fg=CYAN, activebackground=PANEL,
            activeforeground=CYAN, selectcolor=BG, font=("Segoe UI", 8)).grid(
                row=8, column=0, columnspan=2, sticky="w", pady=(9, 5))
        tk.Label(body, text="Por defecto, los metadatos LR_META del archivo son prioritarios. La configuración manual solo se aplica a esta sesión.",
            bg=PANEL, fg=MUTED, font=("Segoe UI", 8), wraplength=410, justify="left").grid(
                row=9, column=0, columnspan=2, sticky="w", pady=(0, 9))
        buttons = tk.Frame(body, bg=PANEL); buttons.grid(row=10, column=0, columnspan=2, sticky="e")
        def apply():
            try:
                values = {key: (None if key == "total_length" and not var.get().strip() else float(var.get().replace(",", ".")))
                          for key, var in variables.items()}
                candidate = {**tool, **values, "tool_type": "V-bit"}
                from vbit_tool_model import normalise_vbit_settings
                normalised = normalise_vbit_settings(candidate)
                if self._last_parsed_program is None or self._last_parsed_source != self.get_text():
                    self._set_status("Espera a que termine la interpretación antes de aplicar la herramienta.", error=True)
                    return
                self._manual_tool_settings = dict(normalised) if use_manual.get() else None
                self.simulator.load_program_text(self.get_text(),
                    display_name=Path(self.current_path).name if self.current_path else "NC Studio · sin guardar",
                    parsed_program=self._last_parsed_program)
                if self._manual_tool_settings:
                    self._apply_manual_tool_to_simulator()
                if len(self.simulator.program.moves) <= 30000:
                    self.simulator.compute_stock(quality_override="Rápida")
                self._set_status("Geometría V-bit actualizada; la retirada 3D se está recalculando.", success=True)
                win.destroy()
            except (ValueError, TypeError) as exc:
                messagebox.showerror("Geometría V-bit no válida", str(exc), parent=win)
        tk.Button(buttons, text="Cancelar", command=win.destroy, bg=PANEL_2, fg=TEXT,
                  relief="flat", padx=12, pady=6).pack(side="right", padx=(5, 0))
        tk.Button(buttons, text="Aplicar", command=apply, bg=CYAN, fg="#062023",
                  relief="flat", padx=14, pady=6, font=("Segoe UI Semibold", 8)).pack(side="right")

    def _apply_manual_tool_to_simulator(self):
        if not self._manual_tool_settings:
            return
        self.simulator.tool.update(self._manual_tool_settings)
        self.simulator.tool["tool_type"] = "V-bit"
        self.simulator.metadata_status = "Herramienta V-bit: configuración manual de NC Studio (sobrescribe LR_META)."
        if getattr(self.simulator, "path3d_gpu", None) is not None:
            self.simulator.path3d_gpu.set_program(self.simulator.program.moves, tool_settings=self.simulator.tool,
                z_scale=float(self.simulator.path3d_z_scale.get().replace("×", "")))

    def _toolbar_button(self, parent, label, command, accent=False, side="right"):
        btn = tk.Button(parent, text=label, command=command, relief="flat", bd=0,
                        bg=CYAN if accent else PANEL_2,
                        fg="#062023" if accent else TEXT,
                        activebackground="#35E5DE" if accent else "#263B51",
                        activeforeground="#06171B" if accent else TEXT,
                        font=("Segoe UI Semibold", 8), padx=11, pady=6, cursor="hand2")
        btn.pack(side=side, padx=(3, 5), pady=7)
        return btn

    # ------------------------------- Editor state and syntax
    def show_sim_tab(self, tab):
        """Trayectorias · UGS (``path``) o Material retirado · 3D (``stock``)."""
        sim = self.simulator
        sim.tabs.select(sim.stock_tab if tab == "stock" else sim.path_tab)

    def open_path(self, path, tab="path"):
        """Carga un .nc en el editor integrado (p. ej. el recién generado) y deja listo el simulador."""
        resolved = str(Path(path).resolve())
        same = self.current_path == resolved and not self._text_dirty
        if not same:
            if not self.confirm_pending_changes():
                return False
            self.selected_line = None
            self._active_line = None
            self._load_file_async(resolved)
        self.show_sim_tab(tab)
        return True

    def get_text(self):
        return self.code.get("1.0", "end-1c")

    def _set_text(self, value):
        self._loading = True
        try:
            self.code.delete("1.0", "end")
            self.code.insert("1.0", value)
            self.code.edit_modified(False)
            self._highlight_syntax()
            self._draw_gutter()
            self._update_cursor_label()
        finally:
            self._loading = False

    def _on_modified(self, _event=None):
        if self._loading or not self.code.edit_modified():
            return
        self.code.edit_modified(False)
        self._text_dirty = True
        self._update_file_label()
        self._schedule_highlight()
        self._update_line_count()
        self._schedule_preview(850)
        self._update_cursor_label()
        self._set_status("Cambios pendientes · actualizando interpretación y simulación…")

    def _schedule_highlight(self):
        if self._syntax_after:
            self.after_cancel(self._syntax_after)
        self._syntax_after = self.after(80, self._highlight_syntax)

    def _highlight_syntax(self):
        """Highlight only visible lines and batch Tk tag operations.

        G-code files commonly contain tens of thousands of generated blocks.
        Rendering colour tags for the whole document on every keystroke is
        wasteful; tags are now built for the viewport and regenerated on scroll.
        """
        self._syntax_after = None
        if not self.winfo_exists():
            return
        try:
            first = self.code.index("@0,0 linestart")
            last_y = max(1, self.code.winfo_height() - 3)
            last = self.code.index(f"@0,{last_y} lineend +1c")
            if self.code.compare(last, "<=", first):
                last = self.code.index(f"{first} + 1 line")
            source = self.code.get(first, last)
        except tk.TclError:
            return
        tags = {name: [] for name in ("comment", "gcode", "mcode", "axis", "parameter")}
        for tag, start, end in syntax_spans(source):
            tags[tag].extend((f"{first}+{start}c", f"{first}+{end}c"))
        for tag, ranges in tags.items():
            self.code.tag_remove(tag, first, last)
            if ranges:
                self.code.tag_add(tag, *ranges)
        self.code.tag_raise("active_line")
        self._draw_gutter()
        self._update_line_count()

    def _schedule_visible_highlight(self):
        if self._highlight_scroll_after:
            try:
                self.after_cancel(self._highlight_scroll_after)
            except tk.TclError:
                pass
        self._highlight_scroll_after = self.after(45, self._highlight_syntax)

    def _update_line_count(self):
        try:
            count = int(self.code.index("end-1c").split(".")[0])
            self.editor_meta.configure(text=f"{count:,} líneas")
        except (tk.TclError, ValueError):
            pass

    def _draw_gutter(self):
        if not hasattr(self, "gutter"):
            return
        self.gutter.delete("all")
        index = self.code.index("@0,0")
        while True:
            info = self.code.dlineinfo(index)
            if info is None:
                break
            y = info[1]
            line_no = int(index.split(".")[0])
            active = line_no == self._active_line
            self.gutter.create_text(43, y, anchor="ne", text=f"{line_no:>4}",
                                    fill=CYAN if active else "#61768C",
                                    font=("Consolas", 9, "bold" if active else "normal"))
            index = self.code.index(f"{index}+1line")
            if self.code.compare(index, "==", "end-1c"):
                break

    def _on_yview(self, first, last):
        self.ybar.set(first, last)
        self._draw_gutter()
        self._schedule_visible_highlight()

    def _scroll_editor(self, *args):
        self.code.yview(*args)
        self._draw_gutter()

    def _on_editor_wheel(self, event):
        if getattr(event, "delta", 0):
            self.code.yview_scroll(int(-event.delta / 120), "units")
        elif getattr(event, "num", None) == 4:
            self.code.yview_scroll(-3, "units")
        elif getattr(event, "num", None) == 5:
            self.code.yview_scroll(3, "units")
        self._draw_gutter()
        return "break"

    def _on_gutter_click(self, event):
        index = self.code.index(f"@0,{event.y}")
        self.code.mark_set("insert", f"{index} linestart")
        self.code.focus_set()
        self._on_cursor_change()

    def _caret(self):
        try:
            self.caret_line = int(self.code.index("insert").split(".")[0])
        except (tk.TclError, ValueError):
            pass
        return self.caret_line

    def _on_cursor_change(self, _event=None):
        """Escribir mueve el cursor y el documento, pero nunca el simulador ni el Inspector."""
        self._caret()
        self._update_cursor_label()

    def _on_key_release(self, event=None):
        self._on_cursor_change()
        if event is not None and event.keysym in NAV_KEYS:      # navegar con el teclado = seleccionar
            self._select_line_from_caret()

    def _on_click_release(self, _event=None):
        self._on_cursor_change()
        self._select_line_from_caret()

    def _select_line_from_caret(self):
        self.selected_line = self._caret()
        self._update_inspector(self.selected_line)
        if self._line_after:
            self.after_cancel(self._line_after)
        self._line_after = self.after(130, self._seek_selected_line)

    def _update_cursor_label(self):
        try:
            line, col = self.code.index("insert").split(".")
            self.line_label.configure(text=f"LÍN {int(line)}  ·  COL {int(col)+1}")
        except (tk.TclError, ValueError):
            pass

    def _seek_selected_line(self):
        self._line_after = None
        try:
            line = int(self.code.index("insert").split(".")[0])
        except (tk.TclError, ValueError):
            return
        if self.selected_line is not None:
            line = self.selected_line
        # Solo si el simulador tiene cargado exactamente este texto: si hay cambios pendientes,
        # los números de línea no coinciden y el salto sería engañoso.
        if (hasattr(self, "simulator") and self.simulator.program.moves
                and self._loaded_source is not None and self._loaded_source == self.get_text()):
            self.simulator.seek_source_line(line)

    def set_active_line(self, line_no):
        try:
            line_no = max(1, int(line_no))
        except (TypeError, ValueError):
            return
        if self._active_line == line_no:
            return
        self._active_line = line_no
        self.code.tag_remove("active_line", "1.0", "end")
        self.code.tag_add("active_line", f"{line_no}.0", f"{line_no}.end+1c")
        self.code.tag_raise("active_line")
        self.gutter.delete("active")
        self._draw_gutter()
        if self.inspector_follow_var.get():
            self._update_inspector(line_no)
        self._auto_scroll_to_line(line_no)

    def _insert_tab(self, _event=None):
        self.code.insert("insert", "    ")
        return "break"

    def _remove_indent(self, _event=None):
        line = self.code.index("insert linestart")
        prefix = self.code.get(line, f"{line}+4c")
        if prefix == "    ":
            self.code.delete(line, f"{line}+4c")
        return "break"

    # ------------------------------- Find / replace
    def show_find(self, replace=False):
        if self._find_window is not None and self._find_window.winfo_exists():
            # Ctrl+H must upgrade an already-open find-only dialog so the
            # replacement field and actions are actually available.
            if replace and not self._find_replace_visible:
                self._find_window.destroy()
                self._find_window = None
            else:
                self._find_window.deiconify()
                self._find_window.lift()
                self._find_entry.focus_set()
                return
        win = tk.Toplevel(self.winfo_toplevel())
        self._find_replace_visible = bool(replace)
        self._find_window = win
        win.title("NC Studio · Buscar y reemplazar")
        win.configure(bg=PANEL)
        win.resizable(False, False)
        win.transient(self.winfo_toplevel())
        body = tk.Frame(win, bg=PANEL, padx=14, pady=12)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="BUSCAR", bg=PANEL, fg=MUTED, font=("Segoe UI", 8, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 4))
        self._find_entry = tk.Entry(body, textvariable=self._find_var, bg=BG, fg=TEXT, insertbackground=TEXT,
                                    relief="flat", font=("Consolas", 10), width=36)
        self._find_entry.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 8), ipady=5)
        tk.Label(body, text="REEMPLAZAR", bg=PANEL, fg=MUTED, font=("Segoe UI", 8, "bold")).grid(row=2, column=0, sticky="w", pady=(0, 4))
        replace_entry = tk.Entry(body, textvariable=self._replace_var, bg=BG, fg=TEXT, insertbackground=TEXT,
                                 relief="flat", font=("Consolas", 10), width=36)
        replace_entry.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(0, 9), ipady=5)
        tk.Button(body, text="Siguiente", command=self.find_next, bg=PANEL_2, fg=TEXT, relief="flat",
                  padx=10, pady=5).grid(row=4, column=0, padx=(0, 4), sticky="ew")
        if replace:
            tk.Button(body, text="Reemplazar", command=self.replace_current, bg=PANEL_2, fg=TEXT,
                      relief="flat", padx=10, pady=5).grid(row=4, column=1, padx=4, sticky="ew")
            tk.Button(body, text="Todo", command=self.replace_all, bg=CYAN, fg="#062023",
                      relief="flat", padx=10, pady=5).grid(row=4, column=2, padx=4, sticky="ew")
        tk.Button(body, text="Cerrar", command=win.destroy, bg=PANEL_2, fg=TEXT,
                  relief="flat", padx=10, pady=5).grid(row=4, column=3, padx=(4, 0), sticky="ew")
        self._find_entry.bind("<Return>", lambda _e: (self.find_next(), "break")[1])
        win.bind("<Escape>", lambda _e: win.destroy())
        win.protocol("WM_DELETE_WINDOW", win.destroy)
        win.geometry(f"390x{198 if replace else 118}+{self.winfo_rootx()+120}+{self.winfo_rooty()+90}")
        self._find_entry.focus_set()

    def _clear_search_hit(self):
        self.code.tag_remove("search_hit", "1.0", "end")

    def find_next(self):
        term = self._find_var.get()
        if not term:
            return False
        self._clear_search_hit()
        start = self.code.index("insert")
        match = self.code.search(term, start, stopindex="end", nocase=True)
        if not match:
            match = self.code.search(term, "1.0", stopindex=start, nocase=True)
        if not match:
            self._set_status(f"No se encuentra: {term!r}", error=True)
            return False
        end = f"{match}+{len(term)}c"
        self.code.tag_add("search_hit", match, end)
        self.code.mark_set("insert", end)
        self.code.see(match)
        self.code.focus_set()
        self._draw_gutter()
        self._set_status(f"Coincidencia encontrada: {match}")
        return True

    def replace_current(self):
        term = self._find_var.get()
        if not term:
            return False
        ranges = self.code.tag_ranges("search_hit")
        if len(ranges) >= 2 and self.code.get(ranges[0], ranges[1]).casefold() == term.casefold():
            start, end = ranges[0], ranges[1]
        else:
            if not self.find_next():
                return False
            ranges = self.code.tag_ranges("search_hit")
            if len(ranges) < 2:
                return False
            start, end = ranges[0], ranges[1]
        self.code.delete(start, end)
        self.code.insert(start, self._replace_var.get())
        self._clear_search_hit()
        self.find_next()
        return True

    def replace_all(self):
        term = self._find_var.get()
        if not term:
            return 0
        source = self.get_text()
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        updated, count = pattern.subn(lambda _m: self._replace_var.get(), source)
        if count:
            insertion = self.code.index("insert")
            self._set_text(updated)
            self.code.mark_set("insert", insertion)
            self._text_dirty = True
            self._update_file_label()
            self._schedule_preview(250)
            self._set_status(f"Reemplazos realizados: {count}", success=True)
        return count

    # ------------------------------- Command completion
    def show_completion(self):
        if self._completion_window is not None:
            try:
                self._completion_window.destroy()
            except tk.TclError:
                pass
            self._completion_window = None
        before = self.code.get("insert linestart", "insert")
        match = re.search(r"([A-Za-z][A-Za-z0-9.]*)$", before)
        prefix = match.group(1).upper() if match else ""
        self._completion_start = f"insert-{len(prefix)}c" if prefix else "insert"
        options = [(word, description) for word, description in COMPLETIONS
                   if not prefix or word.startswith(prefix)]
        if not options:
            options = [(word, desc) for word, desc in COMPLETIONS]
        self._completion_items = options[:14]
        box = self.code.bbox("insert")
        if box is None:
            return
        popup = tk.Toplevel(self.winfo_toplevel())
        self._completion_window = popup
        popup.overrideredirect(True)
        popup.configure(bg=LINE, bd=1)
        listing = tk.Listbox(popup, height=min(8, len(self._completion_items)), width=44,
                             bg="#101B28", fg=TEXT, selectbackground="#155B68",
                             selectforeground="#FFFFFF", relief="flat", bd=0,
                             font=("Consolas", 9), activestyle="none")
        listing.pack(fill="both", expand=True, padx=1, pady=1)
        for word, description in self._completion_items:
            listing.insert("end", f"{word:<5}  {description}")
        if self._completion_items:
            listing.selection_set(0)
            listing.activate(0)
        x = self.code.winfo_rootx() + box[0]
        y = self.code.winfo_rooty() + box[1] + box[3]
        popup.geometry(f"+{x}+{y}")
        listing.bind("<Return>", lambda _e: (self._insert_completion(listing.curselection()), "break")[1])
        listing.bind("<Double-Button-1>", lambda _e: self._insert_completion(listing.curselection()))
        listing.bind("<Escape>", lambda _e: self._close_completion())
        listing.bind("<Up>", lambda _e: self._move_completion(-1))
        listing.bind("<Down>", lambda _e: self._move_completion(1))
        popup.bind("<FocusOut>", lambda _e: self.after(120, self._close_completion))
        listing.focus_set()

    def _move_completion(self, delta):
        popup = self._completion_window
        if popup is None:
            return "break"
        listing = popup.winfo_children()[0]
        selection = listing.curselection()
        index = selection[0] if selection else 0
        index = max(0, min(listing.size()-1, index+delta))
        listing.selection_clear(0, "end")
        listing.selection_set(index)
        listing.activate(index)
        listing.see(index)
        return "break"

    def _insert_completion(self, selection):
        if not selection or not self._completion_items:
            self._close_completion()
            return
        word = self._completion_items[int(selection[0])][0]
        try:
            self.code.delete(self._completion_start, "insert")
            self.code.insert("insert", word + " ")
            self.code.focus_set()
        except tk.TclError:
            pass
        self._close_completion()

    def _close_completion(self):
        popup = self._completion_window
        self._completion_window = None
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass
        try:
            self.code.focus_set()
        except tk.TclError:
            pass

    # ------------------------------- Files
    def _update_file_label(self):
        name = Path(self.current_path).name if self.current_path else "plantilla.nc"
        prefix = "● " if self._text_dirty else ""
        if not self.current_path:
            prefix += "Sin guardar · "
        self.file_label.configure(text=prefix + name)

    def confirm_pending_changes(self):
        if not self._text_dirty:
            return True
        answer = messagebox.askyesnocancel("NC Studio · Cambios sin guardar",
            "El programa tiene cambios sin guardar.\n\n¿Quieres guardarlos antes de continuar?",
            parent=self)
        if answer is None:
            return False
        if answer:
            return bool(self.save_file())
        return True

    def open_file(self):
        if not self.confirm_pending_changes():
            return
        path = filedialog.askopenfilename(parent=self, title="Abrir programa CNC",
            filetypes=[("Programas NC / G-code", "*.nc *.gcode *.tap *.ngc *.cnc"), ("Todos los archivos", "*.*")])
        if path:
            self._load_file_async(path)

    def _load_file(self, path):
        """Synchronous helper reserved for the initial document during startup."""
        data = Path(path).read_text(encoding="utf-8-sig", errors="replace")
        self._apply_loaded_file(path, data)

    def _load_file_async(self, path):
        """Read an external NC on a worker; only the newest requested file wins."""
        self._file_load_generation += 1
        generation = self._file_load_generation
        path = str(Path(path).resolve())
        self._set_status(f"Leyendo archivo NC en segundo plano · {Path(path).name}…")

        def worker():
            try:
                data = Path(path).read_text(encoding="utf-8-sig", errors="replace")
                self._file_queue.put((generation, path, data, None))
            except (OSError, UnicodeError) as exc:
                self._file_queue.put((generation, path, None, str(exc)))

        self._file_thread = threading.Thread(target=worker, name="NCStudioFileReader", daemon=True)
        self._file_thread.start()
        if self._file_poll_after is None:
            self._file_poll_after = self.after(30, self._poll_file_queue)
        return generation

    def _poll_file_queue(self):
        self._file_poll_after = None
        if self._destroyed:
            return
        results = []
        try:
            while True:
                results.append(self._file_queue.get_nowait())
        except queue.Empty:
            pass
        for generation, path, data, error in results:
            if generation != self._file_load_generation:
                continue
            self._file_thread = None
            if error:
                self._set_status(f"No se pudo leer el archivo: {error}", error=True)
                messagebox.showerror("NC Studio", f"No se pudo leer el archivo:\n{error}", parent=self)
                continue
            self._apply_loaded_file(path, data)
            self._schedule_preview(50)
        if self._file_thread is not None:
            self._file_poll_after = self.after(35, self._poll_file_queue)

    def _apply_loaded_file(self, path, data):
        self.current_path = str(Path(path).resolve())
        self._set_text(data)
        self._text_dirty = False
        self._update_file_label()
        if self.on_file_changed:
            self.on_file_changed(self.current_path)
        self._set_status(f"Abierto · {self.current_path}")

    def save_file(self):
        if not self.current_path:
            return self.save_as()
        try:
            Path(self.current_path).write_text(self.get_text(), encoding="utf-8", newline="\n")
            self._text_dirty = False
            self.code.edit_modified(False)
            self._update_file_label()
            self._set_status(f"Guardado · {Path(self.current_path).name}", success=True)
            if self.on_file_changed:
                self.on_file_changed(self.current_path)
            return True
        except OSError as exc:
            messagebox.showerror("NC Studio", f"No se pudo guardar:\n{exc}", parent=self)
            return False

    def save_as(self):
        path = filedialog.asksaveasfilename(parent=self, title="Guardar programa CNC",
            defaultextension=".nc", initialfile=Path(self.current_path).name if self.current_path else "programa.nc",
            filetypes=[("Programa NC", "*.nc"), ("G-code", "*.gcode *.tap *.ngc"), ("Todos", "*.*")])
        if not path:
            return False
        self.current_path = str(Path(path).resolve())
        ok = self.save_file()
        if ok:
            self.file_label.configure(text=Path(path).name)
        return ok

    def validate_program(self):
        source = self.get_text()
        if self._last_parsed_source != source or self._last_analysis_source != source:
            self._pending_validation = True
            self._set_status("Validación didáctica en curso en segundo plano…")
            self._schedule_preview(0)
            return None
        return self._show_validation_results(self._last_parsed_program, self._last_analysis)

    def _show_validation_results(self, program, analysis):
        if program is None or analysis is None:
            return False
        self._render_analysis(analysis)
        warning_count = len(analysis.diagnostics) + len(program.warnings)
        danger_count = sum(1 for _line, severity, _message in analysis.diagnostics if severity == "peligro")
        unsupported = sum(1 for warning in program.warnings if "G2/G3" in warning or "no interpretados" in warning.lower())
        if danger_count:
            self._set_status(f"Validación terminada · {danger_count} peligro(s) potencial(es) · {warning_count} aviso(s). Revisa la pestaña AVISOS Y ERRORES.", error=True)
        elif warning_count:
            self._set_status(f"Validación terminada · {warning_count} aviso(s), {len(program.moves):,} movimientos y {unsupported} limitación(es) de simulación.", error=True)
        else:
            self._set_status(f"Validación didáctica correcta · {len(program.moves):,} movimientos · {program.line_count:,} líneas.", success=True)
        self.preview_state.configure(text=f"{len(program.moves):,} MOVS" + (f" · {warning_count} AVISO(S)" if warning_count else " · OK"),
                                     fg="#F4BC70" if warning_count else CYAN)
        self.learning_panel.select(1 if warning_count else 0)
        return warning_count == 0

    # ------------------------------- Preview synchronisation
    def _create_simulator(self):
        from gcode_simulator import GCodeSimulationWindow
        self.simulator = GCodeSimulationWindow(self.master, self._temp.name if hasattr(self._temp, "name") else self._temp.name,
            self.tool_settings, initial_tab="path", embedded_parent=self.preview_host,
            on_line_change=self.set_active_line)
        # NC Studio prioritises opening/editing latency. Full-quality material
        # calculations remain available from the simulator's explicit controls.
        self.simulator.stock_quality.set("Rápida")
        self.simulator.auto_stock_on_tab = True      # el material solo se calcula al abrir la pestaña 3D

    def _schedule_preview(self, delay=800):
        """Debounce edits, invalidate stale parses and keep Tk responsive."""
        self._preview_generation += 1
        generation = self._preview_generation
        if self._preview_after:
            self.after_cancel(self._preview_after)
        if self._preview_ready_after:
            try:
                self.after_cancel(self._preview_ready_after)
            except tk.TclError:
                pass
            self._preview_ready_after = None
        self._pending_parsed = None
        self._preview_after = self.after(delay, lambda g=generation: self._refresh_preview(g))
        return generation

    def _refresh_preview(self, generation=None):
        """Parse in a worker; no full NC interpretation runs on the Tk thread."""
        self._preview_after = None
        if self._destroyed:
            return
        generation = self._preview_generation if generation is None else generation
        if generation != self._preview_generation:
            return
        source = self.get_text()
        display_name = Path(self.current_path).name if self.current_path else "NC Studio · sin guardar"
        job = (generation, source, display_name, self._analysis_wanted())
        if self._parse_thread is not None:
            # Keep only the newest pending snapshot while a large file is parsed.
            self._queued_parse = job
            return
        self._start_parse(job)

    def _start_parse(self, job):
        generation, source, display_name, want_analysis = job
        self._set_status("Interpretando G-code en segundo plano…")
        def worker():
            try:
                parsed = parse_gcode_text(source)
                analysis = analyze_nc_source(source) if want_analysis else None
                self._parse_queue.put((generation, source, display_name, parsed, analysis, None))
            except Exception as exc:
                self._parse_queue.put((generation, source, display_name, None, None, str(exc)))
        self._parse_thread = threading.Thread(target=worker, name="NCStudioParser", daemon=True)
        self._parse_thread.start()
        if self._parse_poll_after is None:
            self._parse_poll_after = self.after(40, self._poll_parse_queue)

    def _poll_parse_queue(self):
        self._parse_poll_after = None
        if self._destroyed:
            return
        results = []
        try:
            while True:
                results.append(self._parse_queue.get_nowait())
        except queue.Empty:
            pass
        if results:
            # Only one parser is active at a time; the result marks its completion.
            self._parse_thread = None
            for generation, source, display_name, parsed, analysis, error in results:
                if generation != self._preview_generation or source != self.get_text():
                    continue
                if error:
                    self.preview_state.configure(text="ERROR DE INTERPRETACIÓN", fg="#EF6E78")
                    self._set_status(f"No se pudo interpretar el NC: {error}", error=True)
                elif parsed is not None:
                    self._last_parsed_source = source
                    self._last_parsed_program = parsed
                    if analysis is not None:
                        self._last_analysis = analysis
                        self._last_analysis_source = source
                        self._render_analysis(analysis)
                    self._pending_parsed = (generation, source, display_name, parsed)
                    if self._pending_validation and analysis is not None:
                        self._pending_validation = False
                        self._show_validation_results(parsed, analysis)
                    self._try_apply_pending_preview()
        elif self._parse_thread is not None and not self._parse_thread.is_alive():
            self._parse_thread = None

        if self._parse_thread is None and self._queued_parse is not None:
            job = self._queued_parse
            self._queued_parse = None
            if job[0] == self._preview_generation:
                self._start_parse(job)
                return
        if self._parse_thread is not None or self._queued_parse is not None:
            self._parse_poll_after = self.after(40, self._poll_parse_queue)

    def _try_apply_pending_preview(self):
        """Apply the newest parsed document only after an older stock job ends."""
        self._sim_wait_after = None
        if self._destroyed or self._pending_parsed is None:
            return
        generation, source, display_name, parsed = self._pending_parsed
        if generation != self._preview_generation or source != self.get_text():
            self._pending_parsed = None
            return
        if self.simulator.sim_thread and self.simulator.sim_thread.is_alive():
            self._sim_wait_after = self.after(140, self._try_apply_pending_preview)
            return
        self._pending_parsed = None
        if source == self._loaded_source:        # p. ej. tras pedir solo el análisis: nada que recargar
            return
        if not parsed.moves:
            self.preview_state.configure(text="SIN MOVIMIENTOS", fg="#E8A85C")
            self._set_status("La simulación espera a que el programa contenga movimientos G0/G1 con coordenadas.", error=True)
            return
        try:
            self.simulator.load_program_text(source, display_name=display_name, parsed_program=parsed,
                                             preserve_source_line=self._active_line)
            self._loaded_source = source
            if self._manual_tool_settings:
                self._apply_manual_tool_to_simulator()
            self._last_valid_source = source
            self._last_source = source
            count = len(parsed.moves)
            if self.simulator._stock_tab_visible() and count <= 30000:
                self.preview_state.configure(text=f"{count:,} MOVS · 3D RÁPIDO", fg=CYAN)
                self._set_status(f"NC interpretado · {count:,} movimientos · material en cálculo rápido",
                                 error=bool(parsed.warnings))
                self.simulator.compute_stock(quality_override="Rápida")
                if self._preview_ready_after:
                    self.after_cancel(self._preview_ready_after)
                self._preview_ready_after = self.after(300, lambda g=generation: self._check_preview_ready(g))
            else:
                self.preview_state.configure(text=f"{count:,} MOVS · TRAYECTORIA", fg=CYAN)
                self._set_status(f"NC interpretado · {count:,} movimientos · el material 3D se calcula al abrir esa pestaña",
                                 error=bool(parsed.warnings))
        except Exception as exc:
            self.preview_state.configure(text="ERROR DE SIMULACIÓN", fg="#EF6E78")
            self._set_status(f"No se pudo actualizar la simulación: {exc}", error=True)

    def _check_preview_ready(self, generation):
        self._preview_ready_after = None
        if self._destroyed or generation != self._preview_generation:
            return
        sim = self.simulator
        if sim.sim_thread and sim.sim_thread.is_alive():
            self._preview_ready_after = self.after(300, lambda g=generation: self._check_preview_ready(g))
            return
        if sim.stock_result is not None:
            result = sim.stock_result
            self.preview_state.configure(text=f"3D ACTUALIZADO · {result.grid_shape[1]}×{result.grid_shape[0]}", fg=CYAN)
            self._set_status(
                f"Simulación sincronizada · {len(sim.program.moves):,} movimientos · bloque {result.width:.1f}×{result.height:.1f}×{result.stock_thickness_mm:.1f} mm · retirada {result.removed_volume_mm3:.1f} mm³",
                error=bool(sim.program.warnings))
        else:
            self.preview_state.configure(text="PREVISUALIZACIÓN PENDIENTE", fg="#E8A85C")

    def _set_status(self, text, *, error=False, success=False):
        color = "#EF7B83" if error else "#7DD89B" if success else MUTED
        self.status_label.configure(text=str(text), fg=color)
        if self.on_status:
            self.on_status(str(text))

    def _shortcut_open(self, _event=None):
        self.open_file(); return "break"

    def _shortcut_save(self, _event=None):
        self.save_file(); return "break"

    def _shortcut_save_as(self, _event=None):
        self.save_as(); return "break"

    def shutdown(self):
        if self._destroyed:
            return
        self._destroyed = True
        if self._find_window is not None:
            try:
                self._find_window.destroy()
            except tk.TclError:
                pass
        if self._completion_window is not None:
            try:
                self._completion_window.destroy()
            except tk.TclError:
                pass
        self._file_load_generation += 1
        for pending in (self._syntax_after, self._preview_after, self._line_after,
                        self._preview_ready_after, self._parse_poll_after, self._sim_wait_after,
                        self._file_poll_after):
            if pending:
                try:
                    self.after_cancel(pending)
                except tk.TclError:
                    pass
        try:
            self.simulator.close()
        except Exception:
            pass
        try:
            os.unlink(self._temp.name)
        except OSError:
            pass
