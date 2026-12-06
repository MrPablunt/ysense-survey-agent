"""Desktop UI for the ySense survey agent.

Tkinter only (stdlib) so the double-click installer never needs a GUI package.
"""

from __future__ import annotations

import asyncio
import json
import queue
import sys
import threading
import time
import tkinter as tk
from dataclasses import asdict
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from urllib.parse import urlparse

if __package__ in (None, ""):  # launched as `python app/gui.py`
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.agent import SurveyAgent
from app.browser import persistent_chrome
from app.config import BrowserConfig, DEFAULT_DB_PATH, PacingConfig
from app.executor import Executor
from app.healer import Healer
from app.llm import LLMClient, NullLLM, OpenAICompatLLM, close_llm
from app.models import TerminalState
from app.observer import Observer
from app.persona import Persona
from app.router import Router
from app.store import Store
from app.ysense import PANEL_URL

PERSONA_FIELDS: tuple[tuple[str, str], ...] = (
    ("name", "Nombre"),
    ("age", "Edad"),
    ("gender", "Género (mujer/hombre/otro)"),
    ("zip_code", "Código postal"),
    ("city", "Ciudad"),
    ("state", "Estado"),
    ("country", "País"),
    ("education", "Educación (primaria/secundaria/universitaria/posgrado)"),
    ("income_range", "Ingreso (bajo/medio/alto)"),
    ("household_size", "Personas en el hogar"),
    ("children", "Hijos"),
    ("marital_status", "Estado civil"),
    ("years_studying", "Años de estudio"),
    ("race_ethnicity", "Raza / origen"),
    ("religion", "Religión"),
)

LANE_COLORS = {
    "profile": "#1a73e8",
    "rules": "#0b8043",
    "llm": "#a142f4",
    "none": "#d93025",
}

STATE_LABELS = {
    "complete": "Completada",
    "screen_out": "Rechazada (no elegible)",
    "quota_full": "Cupo lleno",
    "error": "Error",
    "loop_detected": "Bucle detectado",
    "in_progress": "En progreso",
}

CRITERION_KEYS = {
    "Mejor pago": "reward",
    "Más rápida": "fast",
    "La primera disponible": "first",
}

# Tkinter finalizes variables in __del__, and a finalization triggered by the
# garbage collector on another thread makes the interpreter raise. Keeping the
# variables alive until the window closes avoids that entirely.
_TK_VARIABLES: list[tk.Variable] = []


def _string_var(*args: object, **kwargs: object) -> tk.StringVar:
    var = tk.StringVar(*args, **kwargs)  # type: ignore[arg-type]
    _TK_VARIABLES.append(var)
    return var


def _bool_var(*args: object, **kwargs: object) -> tk.BooleanVar:
    var = tk.BooleanVar(*args, **kwargs)  # type: ignore[arg-type]
    _TK_VARIABLES.append(var)
    return var


class SurveyApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("Agente ySense — respondedor de encuestas")
        self.root.geometry("1080x760")
        self.root.minsize(940, 640)

        self.events: queue.Queue[tuple[str, object]] = queue.Queue()
        self.thread: threading.Thread | None = None
        self.store = Store(DEFAULT_DB_PATH)
        self.running = False
        self.llm_base = ""
        self._active_llm: LLMClient | None = None
        self.user_ack = threading.Event()
        self.stop_event = threading.Event()

        self._build_styles()
        self._build_widgets()
        self._load_persona()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ----------------------------------------------------------------- styles

    def _build_styles(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Title.TLabel", font=("Segoe UI", 15, "bold"))
        style.configure("Sub.TLabel", font=("Segoe UI", 9), foreground="#5f6368")
        style.configure("H2.TLabel", font=("Segoe UI", 10, "bold"))
        style.configure("Card.TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Run.TButton", font=("Segoe UI", 10, "bold"))
        style.configure("Lane.TLabel", font=("Segoe UI", 9, "bold"))

    # --------------------------------------------------------------- widgets

    def _build_widgets(self) -> None:
        header = ttk.Frame(self.root, padding=(16, 12, 16, 4))
        header.pack(fill="x")
        ttk.Label(header, text="Agente ySense", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Responde encuestas con tu perfil. La demografía la decide tu ficha; el modelo solo redacta texto abierto.",
            style="Sub.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        body = ttk.PanedWindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=12, pady=8)

        left = ttk.Frame(body, padding=(0, 0, 8, 0))
        right = ttk.Frame(body, padding=(8, 0, 0, 0))
        body.add(left, weight=2)
        body.add(right, weight=3)

        self._build_form(left)
        self._build_output(right)

        footer = ttk.Frame(self.root, padding=(16, 4, 16, 12))
        footer.pack(fill="x")
        self.status_var = _string_var(value="Listo")
        ttk.Label(footer, textvariable=self.status_var, style="Sub.TLabel").pack(side="left")
        self.progress = ttk.Progressbar(footer, mode="indeterminate", length=160)
        self.progress.pack(side="right")

    def _build_form(self, parent: ttk.Frame) -> None:
        notebook = ttk.Notebook(parent)
        notebook.pack(fill="both", expand=True)

        # --- panel ySense ------------------------------------------------
        panel_tab = ttk.Frame(notebook, padding=12)
        notebook.add(panel_tab, text="1 · Panel ySense")
        ttk.Label(
            panel_tab,
            text="Abre el panel de ySense, te pide iniciar sesión y responde la encuesta.",
            style="Sub.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 8))

        self.panel_status_var = _string_var(value="Sin conectar")
        ttk.Label(panel_tab, textvariable=self.panel_status_var, style="H2.TLabel").pack(anchor="w")

        panel_actions = ttk.Frame(panel_tab)
        panel_actions.pack(fill="x", pady=(6, 8))
        self.panel_button = ttk.Button(
            panel_actions, text="Abrir panel de ySense", style="Run.TButton", command=self._start_panel
        )
        self.panel_button.pack(side="left")
        self.login_button = ttk.Button(
            panel_actions, text="Ya inicié sesión", command=self._confirm_login, state="disabled"
        )
        self.login_button.pack(side="left", padx=8)

        ttk.Label(panel_tab, text="Elegir con criterio").pack(anchor="w")
        self.criterion_var = _string_var(value="Mejor pago")
        criteria = ttk.Combobox(
            panel_tab,
            textvariable=self.criterion_var,
            values=("Mejor pago", "Más rápida", "La primera disponible"),
            state="readonly",
        )
        criteria.pack(fill="x", pady=(2, 8))

        self.try_next_var = _bool_var(value=True)
        ttk.Checkbutton(
            panel_tab,
            text="Si una encuesta falla, probar con la siguiente",
            variable=self.try_next_var,
        ).pack(anchor="w", pady=(0, 8))

        list_frame = ttk.LabelFrame(panel_tab, text="Encuestas disponibles", padding=6)
        list_frame.pack(fill="both", expand=True)
        columns = ("prov", "title", "reward", "loi")
        self.panel_tree = ttk.Treeview(list_frame, columns=columns, show="headings", height=8)
        self.panel_tree.heading("prov", text="Proveedor")
        self.panel_tree.heading("title", text="Encuesta")
        self.panel_tree.heading("reward", text="Pago")
        self.panel_tree.heading("loi", text="Duración")
        self.panel_tree.column("prov", width=110, stretch=False)
        self.panel_tree.column("title", width=150, stretch=True)
        self.panel_tree.column("reward", width=70, stretch=False, anchor="e")
        self.panel_tree.column("loi", width=70, stretch=False, anchor="e")
        self.panel_tree.pack(fill="both", expand=True)

        self.panel_run_button = ttk.Button(
            panel_tab, text="Responder la encuesta seleccionada", command=self._start_panel_selected
        )
        self.panel_run_button.pack(fill="x", pady=(10, 0))
        self.panel_run_button.configure(state="disabled")

        # --- survey -----------------------------------------------------
        survey_tab = ttk.Frame(notebook, padding=12)
        notebook.add(survey_tab, text="2 · Encuesta")
        ttk.Label(survey_tab, text="URL de la encuesta", style="H2.TLabel").pack(anchor="w")
        self.url_var = _string_var()
        ttk.Entry(survey_tab, textvariable=self.url_var).pack(fill="x", pady=(4, 2))
        ttk.Label(
            survey_tab,
            text="Pega aquí el enlace de ySense (o de cualquier plataforma de encuestas).",
            style="Sub.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 10))

        ttk.Label(survey_tab, text="Nombre interno", style="H2.TLabel").pack(anchor="w")
        self.survey_name_var = _string_var(value="Encuesta")
        ttk.Entry(survey_tab, textvariable=self.survey_name_var).pack(fill="x", pady=(4, 2))

        ttk.Label(survey_tab, text="Pago por encuesta completada (USD)", style="H2.TLabel").pack(anchor="w", pady=(12, 0))
        self.payout_var = _string_var(value="0.00")
        ttk.Entry(survey_tab, textvariable=self.payout_var).pack(fill="x", pady=(4, 2))

        self.headless_var = _bool_var(value=False)
        ttk.Checkbutton(
            survey_tab,
            text="Sin ventana (headless) — no recomendado, algunas plataformas lo detectan",
            variable=self.headless_var,
        ).pack(anchor="w", pady=(12, 0))

        # --- persona ----------------------------------------------------
        persona_tab = ttk.Frame(notebook, padding=12)
        notebook.add(persona_tab, text="3 · Tu ficha")
        ttk.Label(
            persona_tab,
            text="Estos datos son la fuente de verdad de toda la demografía: nunca se inventan.",
            style="Sub.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 8))

        self.persona_vars: dict[str, tk.StringVar] = {}
        for key, label in PERSONA_FIELDS:
            ttk.Label(persona_tab, text=label).pack(anchor="w")
            var = _string_var()
            self.persona_vars[key] = var
            ttk.Entry(persona_tab, textvariable=var).pack(fill="x", pady=(1, 6))

        ttk.Label(persona_tab, text="Idiomas (separados por coma)").pack(anchor="w")
        self.languages_var = _string_var()
        ttk.Entry(persona_tab, textvariable=self.languages_var).pack(fill="x", pady=(1, 6))

        ttk.Label(persona_tab, text="Intereses (separados por coma)").pack(anchor="w")
        self.interests_var = _string_var()
        ttk.Entry(persona_tab, textvariable=self.interests_var).pack(fill="x", pady=(1, 6))

        buttons = ttk.Frame(persona_tab)
        buttons.pack(fill="x", pady=(12, 0))
        ttk.Button(buttons, text="Guardar ficha", command=self._save_persona).pack(side="left")
        ttk.Button(buttons, text="Cargar ficha…", command=self._load_persona_dialog).pack(side="left", padx=6)

        # --- model ------------------------------------------------------
        model_tab = ttk.Frame(notebook, padding=12)
        notebook.add(model_tab, text="4 · Modelo de texto")
        ttk.Label(
            model_tab,
            text="Solo se usa para redactar respuestas abiertas. Si lo dejas vacío, se responden con texto vacío.",
            style="Sub.TLabel",
            wraplength=380,
        ).pack(anchor="w", pady=(0, 8))

        ttk.Label(model_tab, text="Base URL (compatible con OpenAI)").pack(anchor="w")
        self.llm_base_var = _string_var(value="http://localhost:11434/v1")
        ttk.Entry(model_tab, textvariable=self.llm_base_var).pack(fill="x", pady=(2, 8))

        ttk.Label(model_tab, text="Modelo").pack(anchor="w")
        self.llm_model_var = _string_var(value="qwen2.5:3b")
        ttk.Entry(model_tab, textvariable=self.llm_model_var).pack(fill="x", pady=(2, 8))

        ttk.Label(model_tab, text="API key (opcional)").pack(anchor="w")
        self.llm_key_var = _string_var()
        ttk.Entry(model_tab, textvariable=self.llm_key_var, show="•").pack(fill="x", pady=(2, 8))

        ttk.Label(model_tab, text="Velocidad de tecleo (ms por letra)").pack(anchor="w")
        self.typing_var = _string_var(value="90")
        ttk.Entry(model_tab, textvariable=self.typing_var).pack(fill="x", pady=(2, 12))

    def _build_output(self, parent: ttk.Frame) -> None:
        ttk.Label(parent, text="Actividad en vivo", style="H2.TLabel").pack(anchor="w")
        self.log = tk.Text(parent, height=18, wrap="word", font=("Consolas", 9))
        scroll = ttk.Scrollbar(parent, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="top", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        for lane, color in LANE_COLORS.items():
            self.log.tag_configure(lane, foreground=color)
        self.log.tag_configure("muted", foreground="#5f6368")
        self.log.tag_configure("head", foreground="#202124", font=("Consolas", 9, "bold"))

        answers_frame = ttk.LabelFrame(parent, text="Respuestas", padding=6)
        answers_frame.pack(fill="both", expand=True, pady=(10, 0))
        columns = ("q", "resp", "lane")
        self.answers_tree = ttk.Treeview(answers_frame, columns=columns, show="headings", height=10)
        self.answers_tree.heading("q", text="Pregunta")
        self.answers_tree.heading("resp", text="Respuesta")
        self.answers_tree.heading("lane", text="Origen")
        self.answers_tree.column("q", width=220, stretch=True)
        self.answers_tree.column("resp", width=190, stretch=True)
        self.answers_tree.column("lane", width=90, anchor="center")
        self.answers_tree.pack(fill="both", expand=True)
        for lane, color in LANE_COLORS.items():
            self.answers_tree.tag_configure(lane, foreground=color)

        actions = ttk.Frame(parent)
        actions.pack(fill="x", pady=(10, 0))
        self.run_button = ttk.Button(actions, text="Responder encuesta", style="Run.TButton", command=self._start)
        self.run_button.pack(side="left")
        self.stop_button = ttk.Button(actions, text="Detener", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        ttk.Button(actions, text="Abrir carpeta de capturas", command=self._open_fails).pack(side="right")

    # ---------------------------------------------------------------- actions

    def _build_persona(self) -> Persona:
        data: dict[str, object] = {}
        for key, var in self.persona_vars.items():
            raw = var.get().strip()
            if not raw:
                continue
            if key in {"age", "household_size", "children", "years_studying"}:
                try:
                    data[key] = int(raw)
                except ValueError:
                    continue
            else:
                data[key] = raw
        data["languages"] = tuple(p.strip() for p in self.languages_var.get().split(",") if p.strip())
        data["interests"] = tuple(p.strip() for p in self.interests_var.get().split(",") if p.strip())
        return Persona.from_dict(data)

    def _save_persona(self) -> None:
        path = Path.home() / ".ysense_persona.json"
        path.write_text(json.dumps(asdict(self._build_persona()), ensure_ascii=False, indent=2), encoding="utf-8")
        self._log(f"Ficha guardada en {path}", "muted")

    def _load_persona(self) -> None:
        path = Path.home() / ".ysense_persona.json"
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self._apply_persona(data)

    def _load_persona_dialog(self) -> None:
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            messagebox.showerror("No se pudo leer", str(exc))
            return
        self._apply_persona(data)
        self._log(f"Ficha cargada desde {path}", "muted")

    def _apply_persona(self, data: dict) -> None:
        for key, var in self.persona_vars.items():
            if key in data and data[key] is not None:
                var.set(str(data[key]))
        self.languages_var.set(", ".join(data.get("languages") or []))
        self.interests_var.set(", ".join(data.get("interests") or []))

    def _open_fails(self) -> None:
        from app.config import FAILS_DIR

        FAILS_DIR.mkdir(parents=True, exist_ok=True)
        import os
        import subprocess

        if hasattr(os, "startfile"):
            os.startfile(str(FAILS_DIR))  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", str(FAILS_DIR)])

    # --------------------------------------------------------------- running

    def _make_agent(self) -> SurveyAgent:
        persona = self._build_persona()
        self.store.upsert_persona(persona)

        llm = NullLLM()
        base = self.llm_base_var.get().strip()
        self.llm_base = base
        if base:
            llm = OpenAICompatLLM(
                base_url=base,
                model=self.llm_model_var.get().strip() or "qwen2.5:3b",
                api_key=self.llm_key_var.get().strip() or None,
            )
        self._active_llm = llm

        typing_ms = 90
        try:
            typing_ms = max(10, int(self.typing_var.get().strip() or 90))
        except ValueError:
            pass
        pacing = PacingConfig(typing_mu=typing_ms / 1000.0, typing_sigma=typing_ms / 2000.0)

        return SurveyAgent(
            persona=persona,
            store=self.store,
            observer=Observer(),
            router=Router(persona, llm=llm),
            executor=Executor(pacing),
            payout=self._safe_float(self.payout_var.get()),
            on_event=self._on_agent_event,
            should_stop=self.stop_event.is_set,
            panel_host=urlparse(PANEL_URL).netloc.lower(),
            healer=Healer(log=self._panel_log, prompt=self._ask_user),
        )

    def _start(self) -> None:
        url = self.url_var.get().strip()
        if not url:
            messagebox.showwarning("Falta la URL", "Pega el enlace de la encuesta en la pestaña 2.")
            return
        if self.running:
            return

        agent = self._make_agent()

        self.running = True
        self.stop_event.clear()
        self.run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.progress.start(12)
        self.answers_tree.delete(*self.answers_tree.get_children())
        self._log("─" * 46, "muted")
        self._log(f"Abriendo {url}", "head")

        self.thread = threading.Thread(
            target=self._run_agent,
            args=(agent, url, self.survey_name_var.get().strip() or "Encuesta", self.headless_var.get()),
            daemon=True,
        )
        self.thread.start()
        self.root.after(120, self._drain)

    # ------------------------------------------------------------ panel flow

    def _start_panel(self) -> None:
        """Open the ySense panel, sign in, pick a survey and answer it."""
        if self.running:
            return
        criterion = self.criterion_var.get()
        try_next = bool(self.try_next_var.get())
        agent = self._make_agent()
        self._begin_run()
        self.thread = threading.Thread(
            target=self._panel_worker,
            args=(agent, criterion, try_next, None),
            daemon=True,
        )
        self.thread.start()
        self.root.after(120, self._drain)

    def _start_panel_selected(self) -> None:
        """Answer the survey highlighted in the panel list."""
        if self.running:
            return
        selection = self.panel_tree.selection()
        if not selection:
            messagebox.showinfo("Elige una encuesta", "Selecciona una fila de la lista.")
            return
        survey_id = selection[0]
        criterion = self.criterion_var.get()
        try_next = bool(self.try_next_var.get())
        agent = self._make_agent()
        self._begin_run()
        self.thread = threading.Thread(
            target=self._panel_worker,
            args=(agent, criterion, try_next, survey_id),
            daemon=True,
        )
        self.thread.start()
        self.root.after(120, self._drain)

    def _begin_run(self) -> None:
        self.running = True
        self.stop_event.clear()
        self.run_button.configure(state="disabled")
        self.panel_button.configure(state="disabled")
        self.panel_run_button.configure(state="disabled")
        self.stop_button.configure(state="normal")
        self.progress.start(12)
        self.answers_tree.delete(*self.answers_tree.get_children())
        self.user_ack.clear()
        self._log("─" * 46, "muted")

    def _confirm_login(self) -> None:
        """The member says the sign in is done."""
        self.user_ack.set()
        self.login_button.configure(state="disabled")

    def _panel_log(self, message: str) -> None:
        self.events.put(("log", (message, "muted")))

    async def _ask_user(self, message: str) -> bool:
        """Ask the member to act in the browser and wait for the confirmation."""
        self.user_ack.clear()
        self.events.put(("event", ("login", {"message": message, "button": "Listo"})))
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(None, self.user_ack.wait, 600)
        return self.user_ack.is_set()

    def _panel_worker(
        self,
        agent: SurveyAgent,
        criterion: str,
        try_next: bool,
        selected_id: str | None,
    ) -> None:
        try:
            asyncio.run(self._panel_flow(agent, criterion, try_next, selected_id))
        except Exception as exc:
            self.events.put(("log", (f"Error grave: {exc}", "none")))
        finally:
            self.events.put(("done", None))

    async def _panel_flow(
        self,
        agent: SurveyAgent,
        criterion: str,
        try_next: bool,
        selected_id: str | None,
    ) -> None:
        agent.healer = Healer(log=self._panel_log, prompt=self._ask_user)
        self.events.put(("log", ("Conectando con el panel de ySense…", "head")))
        await self._probe_llm()
        try:
            await self._panel_browse(agent, criterion, try_next, selected_id)
        finally:
            await close_llm(self._active_llm)

    async def _panel_browse(
        self,
        agent: SurveyAgent,
        criterion: str,
        try_next: bool,
        selected_id: str | None,
    ) -> None:
        from app.ysense import YSensePanel, choose_survey

        config = BrowserConfig(headless=False)
        async with persistent_chrome(config) as context:
            page = context.pages[0] if context.pages else await context.new_page()
            panel = YSensePanel(page, log=self._panel_log)

            await panel.open_panel()
            signed_in = await panel.request_login(
                ack=self.user_ack,
                on_prompt=lambda: self.events.put(
                    (
                        "event",
                        (
                            "login",
                            {
                                "message": "Inicia sesión en la ventana de Chrome de ySense.",
                                "button": "Ya inicié sesión",
                            },
                        ),
                    )
                ),
            )
            if not signed_in:
                self.events.put(("log", ("No se pudo iniciar sesión en ySense.", "none")))
                return

            # ySense sends the member to the dashboard after signing in, so the
            # survey list has to be loaded again from the panel itself.
            await panel.open_panel()

            surveys = await panel.list_surveys()
            if not surveys:
                self.events.put(
                    ("log", ("El panel no muestra encuestas disponibles ahora mismo.", "none"))
                )
                return
            self.events.put(("event", ("surveys", {"items": surveys})))

            target = None
            if selected_id:
                target = next((s for s in surveys if s.survey_id == selected_id), None)
            if target is None:
                target = choose_survey(surveys, CRITERION_KEYS.get(criterion, "reward"))
            if target is None:
                self.events.put(("log", ("No hay encuestas que responder.", "none")))
                return

            tried: set[str] = set()
            while target is not None:
                if self.stop_event.is_set():
                    self.events.put(("log", ("Detenido por el usuario.", "muted")))
                    return
                self.events.put(("log", (f"Encuesta elegida: {target.label}", "head")))
                survey_page = await panel.open_survey(target)
                result = await agent.run(
                    survey_page,
                    target.url,
                    target.label,
                    navigate=False,
                )
                self.events.put(("result", result))
                if result.status is TerminalState.COMPLETE:
                    return
                if not try_next:
                    return
                tried.add(target.survey_id or target.url)
                target = choose_survey(
                    surveys,
                    CRITERION_KEYS.get(criterion, "reward"),
                    exclude=tried,
                )
                if target is None:
                    self.events.put(("log", ("No quedan encuestas por probar.", "muted")))
                    return

    def _safe_float(self, raw: str) -> float:
        try:
            return float(raw.strip())
        except ValueError:
            return 0.0

    def _run_agent(self, agent: SurveyAgent, url: str, name: str, headless: bool) -> None:
        try:
            config = BrowserConfig(headless=headless)
            asyncio.run(self._drive(agent, url, name, config))
        except Exception as exc:
            self.events.put(("log", (f"Error grave: {exc}", "none")))
        finally:
            self.events.put(("done", None))

    async def _drive(self, agent: SurveyAgent, url: str, name: str, config: BrowserConfig) -> None:
        await self._probe_llm()
        try:
            async with persistent_chrome(config) as context:
                page = context.pages[0] if context.pages else await context.new_page()
                result = await agent.run(page, url, name)
            self.events.put(("result", result))
        finally:
            await close_llm(self._active_llm)

    async def _probe_llm(self) -> None:
        """Tell the user early if the text model is unreachable."""
        base = self.llm_base
        if not base:
            self.events.put(("log", ("Sin modelo de texto: las respuestas abiertas quedarán vacías.", "muted")))
            return
        import httpx

        try:
            async with httpx.AsyncClient(timeout=4.0) as client:
                response = await client.get(f"{base.rstrip('/')}/models")
            response.raise_for_status()
        except Exception as exc:
            self.events.put(
                (
                    "log",
                    (f"Modelo de texto NO disponible ({type(exc).__name__}). Se usará texto vacío.", "none"),
                )
            )
            return
        self.events.put(("log", (f"Modelo de texto disponible en {base}", "muted")))

    def _on_agent_event(self, kind: str, payload: dict) -> None:
        """Called from the worker thread; hands the event to the UI thread."""
        self.events.put(("event", (kind, payload)))

    def _handle_event(self, kind: str, payload: dict) -> None:
        if kind == "log":
            self._log(str(payload.get("text", "")), str(payload.get("lane", "muted")))
        elif kind == "page":
            self._log(
                f"Página {payload['index']}: {payload['title'] or payload['url']} "
                f"({payload['frames']} frame(s), {payload['controls']} control(es))",
                "muted",
            )
        elif kind == "state":
            if payload["state"] != "in_progress":
                self._log(f"Estado detectado: {STATE_LABELS.get(payload['state'], payload['state'])}", "head")
        elif kind == "questions":
            self._log(f"Preguntas detectadas: {payload['total']} (pendientes {payload['pending']})", "muted")
        elif kind == "answer":
            value = payload["value"]
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value)
            self._log(f"  → {payload['prompt'][:70]} = {str(value)[:70]}", payload["lane"])
            note = str(payload.get("note") or "")
            if note:
                self._log(f"      nota: {note}", "muted")
            self._add_answer_row(payload["prompt"], value, payload["lane"])
        elif kind == "submit":
            if payload["ok"]:
                self._log("Enviando formulario…", "muted")
            else:
                self._log("No se encontró botón de envío", "none")
                for reason in payload.get("errors") or []:
                    self._log(f"    {reason}", "none")
        elif kind == "heal":
            self._log(f"Autocorrección: {payload['action']}", "muted")
        elif kind == "login":
            message = str(payload.get("message", ""))
            button = str(payload.get("button") or "Ya inicié sesión")
            self._log(message, "head")
            self.panel_status_var.set(message)
            self.login_button.configure(text=button, state="normal")
        elif kind == "surveys":
            items = payload.get("items") or []
            self._fill_panel_list(items)
        elif kind == "finished":
            self._log(
                f"Terminó: {STATE_LABELS.get(payload['status'], payload['status'])} "
                f"({payload['answers']} respuestas, {payload['duration_ms']} ms)",
                "head",
            )

    def _fill_panel_list(self, items: list) -> None:
        self.panel_tree.delete(*self.panel_tree.get_children())
        for survey in items:
            minutes = f"{survey.minutes} min" if survey.minutes else ""
            self.panel_tree.insert(
                "",
                "end",
                iid=survey.survey_id or survey.url,
                values=(survey.provider, survey.title, survey.reward, minutes),
            )
        children = self.panel_tree.get_children()
        if children:
            self.panel_tree.selection_set(children[0])
            self.panel_run_button.configure(state="normal")

    def _drain(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "log":
                    text, tag = payload  # type: ignore[misc]
                    self._log(str(text), str(tag))
                elif kind == "event":
                    event_kind, event_payload = payload  # type: ignore[misc]
                    self._handle_event(str(event_kind), event_payload)
                elif kind == "login":
                    self._handle_event("login", payload)
                elif kind == "result":
                    self._show_result(payload)
                elif kind == "done":
                    self.running = False
                    self.progress.stop()
                    self.run_button.configure(state="normal")
                    self.panel_button.configure(state="normal")
                    self.login_button.configure(text="Ya inicié sesión", state="disabled")
                    self.stop_button.configure(state="disabled")
                    if self.panel_tree.get_children():
                        self.panel_run_button.configure(state="normal")
                    return
        except queue.Empty:
            pass
        if self.running:
            self.root.after(120, self._drain)

    def _add_answer_row(self, prompt: str, value: object, lane: str) -> None:
        self.answers_tree.insert(
            "",
            "end",
            values=(str(prompt)[:60], str(value)[:60], lane),
            tags=(lane,),
        )

    def _show_result(self, result) -> None:
        state = result.status.value
        label = STATE_LABELS.get(state, state)
        self._log(f"Estado final: {label}", "head")
        self._log(f"Páginas visits: {result.pages_visited} · respuestas: {len(result.answers)} · {result.duration_ms} ms", "muted")
        if result.captures:
            self._log(f"Capturas guardadas en fixtures/fails/: {len(result.captures)} archivo(s)", "none")
        self.status_var.set(f"Terminó: {label}")

    def _stop(self) -> None:
        self.status_var.set("Deteniendo…")
        self.stop_event.set()
        self.running = False
        self.progress.stop()
        self.run_button.configure(state="normal")
        self.stop_button.configure(state="disabled")

    def _release_tk_variables(self) -> None:
        """Unset the Tk variables while the interpreter is still alive.

        Tkinter finalizes them in __del__; if that happens after the window is
        closed, or from the worker thread, the interpreter turns it into an
        exception it swallows.
        """
        variables = [
            *self.persona_vars.values(),
            self.url_var,
            self.survey_name_var,
            self.payout_var,
            self.headless_var,
            self.languages_var,
            self.interests_var,
            self.llm_base_var,
            self.llm_model_var,
            self.llm_key_var,
            self.typing_var,
            self.status_var,
            self.panel_status_var,
            self.criterion_var,
            self.try_next_var,
        ]
        for var in variables:
            try:
                var.__del__()
            except Exception:
                pass

    def _on_close(self) -> None:
        self._stop()
        thread = self.thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=15)
        self._release_tk_variables()
        self.root.destroy()

    def _log(self, text: str, tag: str = "") -> None:
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")


def _open_root() -> tk.Tk:
    """Open the main window, retrying if the Tk library cannot be read.

    Creating the interpreter re-reads tk.tcl and its dependencies from disk;
    on Windows that read occasionally fails and the window would never open.
    """
    last: Exception | None = None
    for attempt in range(3):
        try:
            return tk.Tk()
        except tk.TclError as exc:
            last = exc
            time.sleep(0.7)
    raise last  # type: ignore[misc]


def main() -> None:
    root = _open_root()
    SurveyApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
