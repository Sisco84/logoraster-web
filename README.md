# LogoRaster Web 3.1 · Aether

Aplicación CAM web multiusuario basada en los motores Python de **LogoRaster V8.7.0** (API 3.1.0). Incluye V-Carve, Z-Depth, NC Studio, sesiones de usuario y espacios de trabajo separados para profesorado y alumnado.

## Qué incorpora esta versión

- **Cuentas y sesiones:** login, cierre de sesión, cambio de contraseña, sesiones persistentes con caducidad y contraseñas hash Argon2id (mínimo 12 caracteres en nuevos registros).
- **Roles:** `teacher` y `student`. La primera cuenta de profesor se crea mediante el bootstrap del servidor (producción) o el asistente de primera ejecución (modo local). Un administrador puede emitir invitaciones de un solo uso para otros profesores.
- **Clases:** el profesor crea clases y comparte un código. El alumno crea su cuenta usando ese código o se incorpora después desde el panel.
- **Actividades y entregas CAM/NC:** el profesor publica instrucciones y un NC inicial; el alumno entrega el proyecto actual con NC, modo, parámetros, orígenes e imagen original opcional. Cada reentrega conserva versiones inmutables y el profesor puede abrir una revisión concreta y añadir nota y devolución.
- **Proyectos CAM:** cada usuario puede guardar, abrir y borrar proyectos aislados por propietario. Un proyecto conserva el NC, el modo, una instantánea versionada de parámetros y origen y, para V-Carve/Z-Depth, la imagen fuente cuando se adjunta y cumple los límites. Los proyectos existentes se autosalvan; las revisiones evitan sobrescrituras entre dispositivos e IndexedDB permite recuperar borradores locales, incluso con imagen y parámetros previos a generar NC.
- **Biblioteca CNC:** herramientas y perfiles por material sincronizables manualmente con la cuenta entre dispositivos; la copia local sigue disponible sin conexión.
- **Motores CAM:** los endpoints V-Carve, Z-Depth y NC Studio requieren una sesión válida. Los cálculos CAM se limitan a dos procesos concurrentes por instancia, configurable con `MAX_PARALLEL_CAM`.
- **Seguridad web:** cookies de sesión `HttpOnly`, `SameSite=Strict`, `Secure` en producción, token CSRF ligado a la sesión, Argon2id, limitación de intentos de login por IP/cuenta y de altas por IP, invitaciones de profesor de un solo uso y límites de almacenamiento por usuario.
- **Despliegue público:** Docker, PostgreSQL y Caddy con HTTPS automático.

## Uso local en Windows

1. Descomprime el paquete.
2. Ejecuta `start.bat` o `INICIAR_LOGORASTER_WEB.bat`.
3. La primera ejecución instala las dependencias Python.
4. Abre `http://127.0.0.1:8765`.
5. En una base de datos vacía, el asistente local permite crear la primera cuenta de profesor administrador. Esta ruta de configuración está deshabilitada en producción.

Requisitos: Python 3.11 o superior. La aplicación local utiliza SQLite en `data/logoraster.db`; la clave local de firma/HMAC se guarda en `data/.session_pepper` para mantener las sesiones al reiniciar.

## Despliegue público con dominio, Docker, PostgreSQL y HTTPS

### Requisitos del servidor

- Un VPS o servidor Linux con Docker Engine y el complemento `docker compose`.
- Un dominio o subdominio apuntando mediante DNS A/AAAA a la IP pública del servidor.
- Puertos TCP 80 y 443 abiertos hacia el servidor (Caddy obtiene y renueva los certificados TLS).
- Espacio persistente para el volumen PostgreSQL y copias de seguridad.

### 1. Preparar configuración

Copia `.env.example` a `.env` y edita los valores:

```bash
cp .env.example .env
```

Genera secretos aleatorios. Por ejemplo:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

Usa el primer resultado como `SECRET_KEY` y el segundo como `POSTGRES_PASSWORD`. `POSTGRES_PASSWORD` se recomienda en formato URL-safe, sin `@`, `/` ni `:`. Define también:

- `DOMAIN`: dominio público, por ejemplo `cam.tucentro.es`.
- `BOOTSTRAP_TEACHER_EMAIL`: correo inicial del administrador-profesor.
- `BOOTSTRAP_TEACHER_PASSWORD`: contraseña inicial de al menos 14 caracteres.
- `BOOTSTRAP_TEACHER_NAME`: nombre visible del administrador.

Protege el archivo de configuración:

```bash
chmod 600 .env
```

No publiques ni subas `.env` a Git.

### 2. Arrancar

```bash
docker compose up -d --build
```

Consultar el arranque:

```bash
docker compose logs -f web caddy
```

Cuando DNS y certificados estén listos, entra en `https://DOMAIN` (sustituyendo `DOMAIN` por tu dominio). Caddy sirve la interfaz por HTTPS y reenvía las peticiones al backend interno. PostgreSQL no publica ningún puerto a Internet.

La primera inicialización crea al profesor administrador si ese correo todavía no existe. Una vez comprobado el acceso, puedes quitar `BOOTSTRAP_TEACHER_EMAIL` y `BOOTSTRAP_TEACHER_PASSWORD` de `.env`: las variables son opcionales después del primer arranque y la cuenta permanece en la base de datos.

### 3. Incorporar profesores y alumnos

1. Entra con la cuenta administradora.
2. En «Aula», crea una clase y comparte su código con el alumnado.
3. El alumnado abre la misma URL, selecciona «Crear cuenta» y se registra con el código de su clase.
4. Para incorporar otro profesor, el administrador genera una invitación de un solo uso desde «Administración de cuentas». El profesor utiliza ese código en el formulario de registro.
5. El profesor crea actividades en una clase, añade instrucciones y opcionalmente pega un programa NC inicial.
6. El alumno abre la actividad, prepara el trabajo en cualquiera de los modos CAM o NC Studio y entrega el proyecto actual. El profesor puede revisar el NC o abrir cada versión CAM/NC con sus parámetros e imagen fuente, y devolver comentarios y nota.

Los códigos de clase se pueden regenerar. Al hacerlo, el código anterior deja de admitir nuevas incorporaciones, pero los miembros existentes permanecen en la clase.

### 4. Actualizar y realizar copias de seguridad

Antes de actualizar, realiza una copia de PostgreSQL. Ejemplo:

```bash
mkdir -p backups
docker compose exec -T db sh -lc 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > backups/logoraster-$(date +%Y%m%d-%H%M%S).sql
```

Después actualiza el código y reconstruye:

```bash
docker compose up -d --build
```

Para restaurar en una instalación detenida o de recuperación:

```bash
cat backups/tu-copia.sql | docker compose exec -T db sh -lc 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"'
```

Guarda las copias fuera del propio VPS y prueba periódicamente que se pueden restaurar. Esta entrega usa `SQLAlchemy create_all` para crear las tablas iniciales; antes de futuras modificaciones incompatibles de esquema se deberá introducir Alembic y migraciones versionadas.

## Roles y permisos

| Función | Administrador | Profesor | Alumno |
|---|---:|---:|---:|
| Usar V-Carve, Z-Depth y NC Studio | Sí | Sí | Sí |
| Guardar sus propios proyectos | Sí | Sí | Sí |
| Crear clases | Sí | Sí | No |
| Compartir/regenerar código de clase | Sí | Sí | No |
| Publicar actividades | Sí | Sí | No |
| Ver entregas de su clase | Sí | Sí | No |
| Entregar proyectos CAM/NC versionados | No aplica | No aplica | Sí |
| Enviar devoluciones y notas | Sí | Sí | No |
| Crear invitaciones de profesor | Sí | No | No |

## Límites actuales y advertencias

- Los archivos de imagen subidos para generar V-Carve/Z-Depth se procesan temporalmente durante el cálculo. Al guardar explícitamente un proyecto CAM, se puede conservar también la imagen original, el modo, los parámetros editables, los orígenes y métricas de referencia; al reabrirlo se restauran los controles y la imagen. Los proyectos NC externos pueden guardarse sin imagen.
- Límites de proyectos por cuenta: 200 proyectos, 100 MB acumulados de texto NC y 100 MB acumulados de imágenes fuente. Cada imagen de proyecto admite hasta 12 MB y 64 megapíxeles; la instantánea de parámetros admite hasta 1 MB. Las entregas del Aula tienen cuotas por alumno de 100 MB para NC/parámetros y 100 MB para imágenes; cada imagen se valida con los mismos límites de proyecto. Se conservan hasta 50 versiones por actividad y alumno. Los archivos para generación CAM admiten hasta 25 MB y el texto NC, 15 millones de caracteres.
- Los ejercicios se asignan a una clase completa. El profesor ve las entregas, abre cualquier versión inmutable del proyecto CAM/NC y puede añadir una devolución y una nota de 0 a 100. Se conservan hasta 50 versiones por entrega.
- El registro público de alumnos está cerrado por defecto: hace falta un código de clase. Puede abrirse con `ALLOW_OPEN_STUDENT_REGISTRATION=true`, pero no se recomienda en un servidor público sin controles adicionales.
- El registro limita a 12 altas por IP y hora; el inicio de sesión limita a 10 intentos por combinación de IP/correo cada 15 minutos. Las invitaciones para profesores caducan a los 7 días y se consumen una sola vez.
- Esta primera entrega no incluye verificación de correo, envío de correo, recuperación automática de contraseña, MFA, gestión avanzada de bajas ni política de privacidad/cookies. El cambio de contraseña sí está disponible dentro de la cuenta. Para un centro real, informa a los usuarios del tratamiento y conservación de sus datos y establece un procedimiento de soporte y recuperación antes de abrir el servicio a gran escala.
- El modo de producción exige `DATABASE_URL` apuntando a PostgreSQL, `SECRET_KEY` de al menos 32 caracteres y `COOKIE_SECURE=true`. El despliegue Compose ya configura estos valores. El despliegue Compose está pensado como una sola instancia de aplicación con una base PostgreSQL. No escales horizontalmente sin revisar límites de carga, procesos CAM, migraciones y almacenamiento.
- La simulación sigue siendo 2.5D por campo de alturas. No representa socavados ni verifica colisiones con mordazas, fijaciones o portaherramientas. No es una certificación de seguridad de máquina.
- **Alcance del intérprete NC (fresado 3 ejes):** G0/G1 modales; arcos G2/G3 aproximados en los planos G17/G18/G19 (XY/XZ/YZ) con los offsets I/J, I/K o J/K correspondientes, o R, incluida interpolación helicoidal en el eje perpendicular; y expansión geométrica para simulación de G73/G81/G82/G83 en G17, con G90/G91, G20/G21, parámetros de ciclo modales básicos, L y retorno G98/G99. La expansión conserva el número de línea fuente del ciclo. G82 informa de sus pausas P, pero esas pausas todavía no se incluyen en la estimación de tiempo. El retroceso corto/reentrada de G73/G83 usa 0,254 mm como aproximación visual y puede diferir del control.
- **No es un intérprete universal ni un postprocesador:** ISO 6983 define un formato de programa; la sintaxis exacta, ciclos y extensiones dependen del control y su versión. G84-G89, macros, subprogramas, sondeo, compensaciones de herramienta y offsets que requieren tablas/controlador no se reconstruyen completamente. Se muestran advertencias o se omiten para evitar inventar trayectorias.
- Comprueba siempre el G-code en el control de máquina y realiza una prueba en el aire. La simulación 2.5D no certifica seguridad ni comprueba colisiones reales.

## Variables de entorno

| Variable | Uso |
|---|---|
| `APP_ENV` | `development` o `production` |
| `SECRET_KEY` | Secreto HMAC de sesiones; obligatorio en producción (mínimo 32 caracteres) |
| `DATABASE_URL` | URL SQLAlchemy; Compose usa PostgreSQL + psycopg |
| `LOGORASTER_DATA_DIR` | Directorio de datos local |
| `COOKIE_SECURE` | `true` para HTTPS (Compose lo activa) |
| `SESSION_TTL_DAYS` | Duración de sesión, por defecto 14 días |
| `BOOTSTRAP_TEACHER_EMAIL` | Cuenta inicial de administrador-profesor |
| `BOOTSTRAP_TEACHER_PASSWORD` | Contraseña inicial, mínimo 14 caracteres |
| `BOOTSTRAP_TEACHER_NAME` | Nombre inicial |
| `ALLOW_OPEN_STUDENT_REGISTRATION` | Permitir alumnos sin código; por defecto `false` |
| `MAX_PARALLEL_CAM` | Cálculos CAM concurrentes por proceso; por defecto 2 |

## API principal

- `GET /api/health`
- `POST /api/auth/login`, `POST /api/auth/register`, `POST /api/auth/logout`, `POST /api/auth/change-password`, `GET /api/auth/me`
- `GET/POST /api/projects`, `GET/DELETE /api/projects/{id}`
- `GET/POST /api/classrooms`, `POST /api/classrooms/join`, `POST /api/classrooms/{id}/rotate-code`
- `POST /api/classrooms/{id}/exercises`, `GET /api/exercises`, `POST /api/exercises/{id}/submit`
- `GET /api/exercises/{id}/submissions`, `POST /api/submissions/{id}/feedback`
- `POST /api/vcarve`, `POST /api/zdepth`, `POST /api/nc/parse`, `POST /api/nc/analyze`, `POST /api/nc/stock`

Todos los endpoints de CAM, proyectos, clases y actividades requieren sesión. Las peticiones que modifican datos requieren el encabezado `X-CSRF-Token` vinculado a la cookie de sesión.

## Pruebas

```bash
python -m pip install -r requirements-test.txt
python -m pytest -q
```

Las pruebas cubren los motores heredados, autenticación, permisos por rol, aislamiento de proyectos, clases, invitaciones de profesor, actividades, entregas, devoluciones, CSRF y servicio de frontend.


### CAM image setup and XY references (2026-12-05)
- Importing a new image in V-Carve or Z-Depth sets the workpiece height to 180 mm and calculates X width from the source image aspect ratio, regardless of the keep-ratio toggle. Users can then edit dimensions normally.
- V-Carve and Z-Depth V-bit angle default to 90 degrees; importing a new image reapplies that angle. Other Z-Depth tool families remain selectable.
- The orange dot identifies the geometric centre of the source image independently of the selected machining origin. A separate amber/cyan-highlighted crosshair and `X0 Y0` label identifies a non-central active origin; when the origin is at the centre, the orange dot is also X0/Y0.
- The optional V-Carve grid includes signed coordinate reference labels every 50 mm along the upper and left edges, measured from the selected XY origin.
- The implementation is in `web/app.js`; `web/style.css` is untouched.
