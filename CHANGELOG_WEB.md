# LogoRaster Web · Changelog

## Interfaz más legible — 2027-01-02

- Ningún texto por debajo de 11 px (había de 7 a 10 px).
- La cabecera muestra la fresa con la que se calcula en V-Carve y Z-Depth, no la seleccionada en la biblioteca.
- Sin imagen, «Generar» abre el selector de imagen.
- Barras del visor, de resultado y de NC Studio reordenadas, sin solapes entre 1000 y 1920 px. Más visor en portátiles pequeños.
- Móvil: sin botones duplicados ni menú en la pantalla de acceso.

## Panel de uso — 2026-12-26

- Panel solo para el administrador: entradas, programas V-Carve y Z-Depth, simulaciones 3D, errores, tiempo medio e invitados eliminados, por día.
- Tabla nueva `usage_daily` con recuentos diarios. No guarda usuarios, IP ni contenido de archivos.

## Revisión general — 2026-12-23

### Corregido
- Simulador: un ciclo G73/G81/G82/G83 después de movimientos modales (`X10` sin repetir G0/G1) partía de una posición antigua y colocaba mal los taladros o el retorno G98.
- Simulador: los bloques posteriores a M2/M30 ya no se simulan; se avisa de ellos.
- Validar: la retirada vertical de la herramienta ya no se marca como peligro. Los G0 que cruzan material, salen en diagonal o bajan en rápido siguen avisando.
- Validar: G92, G53, G28 y similares ya no cuentan como desplazamientos.
- Interfaz: error JavaScript que impedía rellenar el desglose de tiempo CAM; controles solapados en NC Studio; en móvil la página no llegaba a «Descargar NC».
- Cuentas: límite de 80 altas por hora y conexión con código de clase válido (12 sin él); los espacios alrededor del correo ya no impiden entrar.

### Rendimiento
- Z-Depth: holgura de barrido con solución exacta en lugar de búsqueda iterativa (diferencia máxima medida: 0,001 mm en Z).
- V-Carve línea central: ordenación y cobertura vectorizadas, con el mismo G-code.

### Seguridad y mantenimiento
- Imágenes CAM limitadas a 64 megapíxeles antes de descomprimirlas; cabeceras de seguridad también sin Caddy.
- Al arrancar se borran los invitados con más de un día y sin ninguna sesión, junto con sus proyectos: nadie puede volver a abrirlos.

## V2.0.0 — Aula multiusuario y despliegue

### Cuentas y seguridad
- Autenticación con contraseña Argon2id.
- Sesiones opacas almacenadas en base de datos; cookies HttpOnly, SameSite Strict y Secure en producción.
- CSRF token por sesión en todas las operaciones de escritura, excepto login/registro/primera configuración.
- Limitación de intentos de login por IP y cuenta.
- Cambio de contraseña y revocación de las demás sesiones.
- Asistente de primer administrador solo en modo local/desarrollo; en producción se usa bootstrap de entorno.
- Registro de alumnos con código de clase por defecto; invitaciones de profesor de un solo uso emitidas por administración.

### Aula
- Roles administrador/profesor y alumno.
- Clases con códigos de incorporación y regeneración de código.
- Actividades de clase con instrucciones y NC de partida opcional.
- Entrega de G-code por alumnado.
- Revisión de entregas, nota y devolución del profesor.
- Proyectos NC aislados por usuario, con límites de cantidad y tamaño.

### CAM y despliegue
- Endpoints de V-Carve, Z-Depth y NC Studio protegidos por sesión.
- Límite de concurrencia CAM por instancia.
- SQLite para ejecución local y PostgreSQL para despliegue.
- Dockerfile, Docker Compose, Caddy y HTTPS automático.
- Healthcheck, variables de entorno y documentación de backup/restore.

### Pendiente para una publicación institucional amplia
- Verificación de correo y recuperación de contraseña por correo.
- MFA, gestión avanzada de cuentas/bajas, privacidad y retención formal.
- Migraciones Alembic antes de futuras alteraciones incompatibles de esquema.
- Almacenamiento opcional de imágenes fuente y parámetros completos de proyecto.

## V1.1.0 — Rendimiento web
- Editor NC virtualizado.
- Inspector de operaciones.
- Navegación 3D WebGL2.
- Campo de alturas 2.5D y renderizado de la fresa V.

## V1.0.0 — Primera conversión web
- FastAPI local.
- V-Carve, Z-Depth y NC Studio adaptados al navegador.
- Motores Python de LogoRaster V8.6.


### Endurecimiento para producción

- El perfil `APP_ENV=production` exige `SECRET_KEY` de al menos 32 caracteres, cookies `Secure` y `DATABASE_URL` PostgreSQL.
- Las nuevas cuentas requieren contraseñas de al menos 12 caracteres.
- Se limita el registro a 12 intentos por IP y hora, además del límite de inicio de sesión por IP/correo.
- La imagen Docker ya no instala herramientas de compilación que no necesita en ejecución.
