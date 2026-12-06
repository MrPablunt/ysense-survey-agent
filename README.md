# Agente ySense — respondedor automático de encuestas

Un programa de escritorio que **responde encuestas por ti** con los datos de tu ficha personal,
usando un Chrome real (no una ventana invisible) que se comporta como una persona: pausa,
hace scroll, escribe letra por letra y pulsa el botón de enviar.

**No necesitas saber programar.** Si puedes hacer doble clic en un archivo, ya puedes usarlo.

- Descargar: <https://github.com/MrPablunt/ysense-survey-agent>
- Código completo: <https://github.com/MrPablunt/ysense-survey-agent>

---

## 1. ¿Qué es y qué hace?

Es una **ventana de escritorio** (como el Bloc de notas) con cuatro pestañas y un panel de actividad.
La pestaña principal abre el **panel de ySense**, te pide iniciar sesión, te muestra las encuestas
disponibles, elige una y la responde completa por ti. También puedes pegarle el enlace de cualquier
otra encuesta a mano.

Cada respuesta queda guardada en una base de datos en tu propia computadora, junto con el dinero
estimado que esa encuesta paga.

### El flujo completo, paso a paso

1. **Tú pulsas "Abrir panel de ySense"** (o pegas el enlace de una encuesta en la pestaña 2).
2. **El programa abre Chrome** con tu perfil guardado, para que las plataformas te reconozcan
   como la misma persona de siempre.
3. **Te pide iniciar sesión** en la ventana de Chrome. **Tú escribes tu usuario y tu contraseña**;
   el programa nunca los ve ni los guarda. En cuanto terminas, sigue solo.
4. **Lee el panel** y trae la lista de encuestas disponibles: proveedor, pago y duración.
5. **Elige una** (la de mejor pago, la más rápida, o la que tú marques en la lista).
6. **Abre la encuesta** haciendo clic en la fila, y se encarga de la pantalla de bienvenida,
   los consentimientos y los avisos que se ponen en medio.
7. **Decide la respuesta** de cada pregunta usando tres carriles:
   - **Perfil** — si la pregunta es demográfica (edad, código postal, nivel educativo…), la respuesta
     sale **de tu ficha**, nunca de internet y nunca del modelo de lenguaje.
   - **Reglas** — si la pregunta tiene opciones conocidas ("¿Qué tan satisfecho está?"), se elige
     con reglas fijas y coherentes con tu ficha.
   - **Modelo de texto** — solo para preguntas abiertas ("¿Qué podríamos mejorar?"), se redacta
     una o dos frases **en el idioma de la encuesta**.
8. **Contesta como una persona**: hace clic, espera un tiempo aleatorio, escribe letra por letra.
9. **Envía** el formulario y detecta qué pasó: completada, sin elegibilidad, cupo lleno, error o bucle.
10. **Guarda todo** en `data/ysense.sqlite3` y, si algo falla, guarda una foto y el HTML de la
    página en `fixtures/fails/` para poder revisarlo.

### ¿Se cumplió el objetivo original?

Sí, punto por punto. Estos eran los requisitos y así se cumplieron:

| Requisito | Estado | Dónde vive |
|---|---|---|
| Chrome persistente con `--user-data-dir`, **no headless** | Cumple | [app/browser.py](app/browser.py), [app/config.py](app/config.py) |
| Toda la demografía sale de la ficha, **nunca del LLM** | Cumple | [app/router.py](app/router.py) (carril `profile`) |
| Hash de página para detectar bucles; abandona en la 2ª repetición | Cumple | [app/observer.py](app/observer.py) (`page_hash`), [app/agent.py](app/agent.py) |
| Cada fallo guarda **HTML + PNG** en `fixtures/fails/` | Cumple | [app/observer.py](app/observer.py) (`capture_failure`) |
| Respuestas abiertas en el idioma de la encuesta, 1–2 frases | Cumple | [app/router.py](app/router.py) |
| Tests y harness de fixtures escritos primero, sin red | Cumple | `tests/`, `demo/site/` (91 pruebas en verde) |
| Abrir ySense, pedir el inicio de sesión, elegir y responder una encuesta | Cumple | [app/ysense.py](app/ysense.py), [app/gui.py](app/gui.py) |
| Detectar y autocorregir fallos del camino | Cumple | [app/healer.py](app/healer.py) |

---

## 2. Cómo usarlo (manual para no programadores)

### Paso 0 — Lo único que necesitas tener instalado

- Windows 10 o 11.
- **Google Chrome** instalado (https://www.google.com/chrome). Si ya lo usas, ya lo tienes.
- unos ~1.5 GB de disco libre para la instalación.

Nada más. Ni Python, ni Node, ni cuentas de servicio.

### Paso 1 — Instalar

1. Descarga el proyecto desde <https://github.com/MrPablunt/ysense-survey-agent>
   (botón verde **Code → Download ZIP**) y descomprime el ZIP en una carpeta, por ejemplo
   `C:\Agente`.
2. **Haz doble clic en `INICIAR.bat`.**

![Ventana principal, pestaña 1](docs/capturas/01-pestana-panel.png)

> Lo que verás primero: una ventana de consola que dice *"Instalando dependencias…"*.
> Puede tardar 2–5 minutos la primera vez. Cuando termine, **la ventana de la app se abre sola**.
> No tienes que hacer nada más: ni pulsar Enter, ni cerrar la consola.

Si prefieres ver el detalle de la instalación, haz doble clic en **`CONSOLA.bat`**, que instala
y además te abre una terminal con los logs.

### Paso 2 — Pestaña 1 · Panel ySense (la principal)

![Pestaña 1 Panel ySense](docs/capturas/01-pestana-panel.png)

| Botón / opción | Qué hace |
|---|---|
| **Abrir panel de ySense** | Abre Chrome en el panel de ySense. Si no has iniciado sesión, el programa te lleva a la página de acceso y te lo pide. |
| **Ya inicié sesión** | Lo pulsas cuando ya hayas entrado con tu usuario y tu contraseña en la ventana de Chrome. |
| **Elegir con criterio** | *Mejor pago*, *Más rápida* o *La primera disponible*. |
| **Si una encuesta falla, probar con la siguiente** | Si una encuesta se queda atascada o te rechaza, el programa prueba con otra de la lista sin que hagas nada. |
| **Encuestas disponibles** | La lista real del panel: proveedor, pago y duración. Puedes seleccionar tú mismo cualquiera. |
| **Responder la encuesta seleccionada** | Responde la fila que hayas marcado. |

**Lo único que tienes que hacer tú es iniciar sesión.** El usuario y la contraseña los escribes
tú en la ventana de Chrome; el programa no los ve, no los guarda y nunca te los pide por escrito.

![Panel de ySense con la lista y la encuesta terminada](docs/capturas/02-pestana-panel-resultado.png)

### Paso 3 — Pestaña 2 · Encuesta (opcional)

![Pestaña 2 Encuesta](docs/capturas/03-pestana-encuesta.png)

Si ya tienes el enlace de una encuesta (de ySense o de cualquier otra plataforma), lo pegas aquí.

| Campo | Qué poner |
|---|---|
| **URL de la encuesta** | El enlace que te dio la plataforma. Pégalo tal cual. |
| **Nombre interno** | Un nombre para reconocerla en tus registros (ej. "CPX-Banco-Sept"). Opcional. |
| **Pago por encuesta completada (USD)** | Lo que te pagan por completarla. Opcional, solo para tus cuentas. |
| **Sin ventana (headless)** | **Déjalo sin marcar.** Algunas plataformas detectan el navegador sin ventana y te bloquean. |

### Paso 4 — Pestaña 3 · Tu ficha (la parte más importante)

![Pestaña 3 Tu ficha](docs/capturas/04-pestana-ficha.png)

Aquí escribes **cómo eres**. Esta información es la fuente de verdad de todas las respuestas
demográficas: el programa **nunca se inventa** un dato ni le pide datos al modelo de lenguaje.

Rellena al menos: nombre, edad, género, código postal, ciudad, estado, país, educación e ingreso.
Los campos que dejes vacíos simplemente no se enviarán.

- **Guardar ficha** — guarda tus datos en el computador para la próxima vez.
- **Cargar ficha…** — recupera la que guardaste.

### Paso 5 — Pestaña 4 · Modelo de texto (opcional)

![Pestaña 4 Modelo de texto](docs/capturas/05-pestana-modelo.png)

Solo se usa para redactar **preguntas abiertas**. Es cualquier servicio compatible con OpenAI
(OpenAI, Ollama, LM Studio, Together, OpenRouter…):

| Campo | Ejemplo |
|---|---|
| **Base URL** | `https://api.openai.com/v1` o `http://localhost:11434/v1` |
| **Modelo** | `gpt-4o-mini` o `llama3.1` |
| **API key** | Tu llave. Si dejas vacío y el servicio no la pide, funciona igual. |
| **Velocidad de tecleo** | 60 = como una persona normal. Puedes dejarlo así. |

> **Si lo dejas vacío, todo funciona igual**: las preguntas abiertas se responden con texto vacío
> y las demográficas se contestan con tu ficha. La app te avisa en el registro si el modelo no
> responde, antes de empezar.

### Paso 6 — Ejecutar

Desde la pestaña del panel, con **"Abrir panel de ySense"** o **"Responder la encuesta
seleccionada"**. Se abrirá Chrome y verás el trabajo en vivo:

![Ejecución en vivo](docs/capturas/06-ejecucion.png)

- **Actividad en vivo**: te dice qué está haciendo en cada momento.
- **Detener**: corta la corrida en cualquier instante.

Si el flujo se atasca (pantalla de bienvenida, botón que no aparece, página repetida), el programa
intenta arreglarlo solo y te lo dice: *"Autocorrección: continuó con «Begin Survey»"*.
Lo único que no puede resolver solo es un **CAPTCHA**: en ese caso te pide que lo resuelvas en
la ventana de Chrome.

### Paso 7 — El resultado

![Respuestas](docs/capturas/07-respuestas.png)

En **Respuestas** ves cada pregunta, lo que se respondió y **de dónde salió**:

| Origen | Significado |
|---|---|
| `profile` | Salió de tu ficha. |
| `rules` | La decidió una regla fija del programa. |
| `llm` | La redactó el modelo de texto (solo preguntas abiertas). |

El estado final aparece arriba: **Completada**, **Sin elegibilidad**, **Cupo lleno**, **Error**
o **Bucle detectado**.

### Dónde queda la información

| Qué | Dónde |
|---|---|
| Respuestas, encuestas y dinero estimado | `data/ysense.sqlite3` |
| Fotos y HTML de los fallos | `fixtures/fails/` |
| Perfil de Chrome (para que no te bloqueen) | `data/chrome-profile/` |

Puedes abrir la carpeta de fallos con el botón **"Abrir carpeta de capturas"**.

---

## 3. Problemas frecuentes

**No se abre la ventana y sale un error de Tcl**
Cierra el programa y vuelve a hacer doble clic en `INICIAR.bat`. El programa reintenta solo
hasta 3 veces, pero a veces el antivirus bloquea la lectura de archivos y hay que reintentarlo.

**El panel no muestra encuestas**
Casi siempre es que la sesión no quedó iniciada: el programa abre la página de acceso, tú
escribes tu usuario y contraseña, y pulses **"Ya inicié sesión"**. Si la lista sigue vacía,
espera unos segundos a que cargue o revisa que tu cuenta tenga encuestas disponibles.

**Aparece un CAPTCHA**
El programa no puede resolverlo: te lo pide y tú lo resuelves en la ventana de Chrome. Cuando lo
pases, la corrida sigue sola.

**"No se encontró botón de envío"**
La página usa un botón con un texto poco común (por ejemplo "¡Vamos!"). El registro te muestra
qué se buscó exactamente. Puedes renombrar el botón en la página, o reportarlo para agregarlo
a la lista de textos reconocidos.

**La plataforma me bloquea o dice que ya respondí**
Ocurre cuando la misma cuenta responde demasiadas veces. Es normal en este tipo de sitios: usa
encuestas distintas, con pausas entre una y otra.

**El modelo de texto dice "NO disponible"**
La URL base, el modelo o la llave no son correctos. Revisa que la base termine en `/v1`.
Puedes seguir usando el programa sin modelo: solo las preguntas abiertas quedarán vacías.

---

## 4. Sobre ySense en particular

El agente **no está amarrado a ySense**: funciona con cualquier plataforma de encuestas
(CPX, Dynata, YourSurvey, LimeSurvey, SurveyMonkey, Google Forms…) porque lee el DOM,
detecta los controles y usa reglas genéricas.

En el caso concreto de ySense, el programa ya habla con el panel real:

1. **Abre `https://www.ysense.com/surveys`** con Chrome y comprueba si hay sesión iniciada
   (la cookie `__urqm` que el propio sitio define).
2. Si no la hay, **te lleva a `https://www.ysense.com/login`** y espera a que entres tú.
3. **Lee la tabla de encuestas ya renderizada** (proveedor, pago y minutos por fila), incluyendo
   las que aparecen al hacer scroll, y las muestra en la lista.
4. **Abre la encuesta** haciendo clic en la fila; si el proveedor la abre en otra pestaña, la
   detecta y sigue ahí.
5. **Si algo falla**, el sanador ([app/healer.py](app/healer.py)) busca el botón de bienvenida
   ("Begin Survey", "I Agree", "Siguiente"…), el aviso de cookies, el botón de envío con otro
   nombre, pulsa Enter, recarga la página, o te pide resolver un CAPTCHA. Solo si se rinde
   del todo pasa a la siguiente encuesta de la lista.

Lo que **no** puede hacer es inventarse una encuesta de ySense: solo aparecen las que tu cuenta
tiene disponibles en ese momento, y la respuesta que envías es una encuesta real de un proveedor
real. Úsalo solo con encuestas donde tengas autorización.

---

## 5. Para los que sí programan

```
app/observer.py     captura el DOM (incluidos iframes), marca controles visibles y calcula el hash anti-bucle
app/normalizer.py   DOM -> Question tipada (radio, select, checkbox, texto, matriz)
app/router.py       3 carriles: profile (ficha) -> rules (regex) -> llm (texto abierto)
app/executor.py     acciones con ritmo gaussiano y envío del formulario
app/classifier.py   complete | screen_out | quota_full | error | loop_detected
app/store.py        SQLite: persona, encuestas, respuestas, capturas, ingresos
app/browser.py      Chrome persistente (--user-data-dir, headed)
app/ysense.py       driver del panel de ySense: login, listado, elección y apertura de encuesta
app/healer.py       autocorrección: interstitiales, consentimientos, envío, CAPTCHA, recarga
app/gui.py          interfaz de escritorio en Tkinter
app/agent.py        orquestación: snapshot -> normalizar -> rutear -> ejecutar -> sanar
demo/site/          sitio de prueba en local (sin internet), incluido un panel falso de ySense
tests/              91 pruebas, todas en verde
```

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -r requirements.txt -r requirements-dev.txt
.venv/Scripts/python -m pytest -q
```

Herramientas de desarrollo:

```bash
python tools/explore_ysense.py https://www.ysense.com/surveys   # vuelca el DOM real de una página
python tools/capture_gui.py                                      # regenera las capturas del manual
```

---

## Aviso

Responder encuestas automáticamente puede violar los términos de uso de la plataforma y
provocar el bloqueo de tu cuenta. Úsalo solo con encuestas donde tengas autorización
(experimentos pagados, encuestas propias, o programas que lo permitan explícitamente).
