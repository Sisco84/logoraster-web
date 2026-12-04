# LogoRaster Web 3.0 · Plan de evolución

Estado: diseño y desarrollo en la rama `v3.0-dev`. La rama `main` y el servicio publicado se mantienen intactos hasta que una entrega supere las comprobaciones y sea aprobada.

## Objetivo

Convertir LogoRaster Web en una aplicación CAM/CNC completa, profesional y educativa, preservando las capacidades útiles de LogoRaster V8.6 y ampliándolas para el navegador. El aula, el taller CAM y NC Studio deben formar un único entorno, no productos separados.

## Reglas de desarrollo

1. No eliminar ni simplificar funciones CAM existentes por motivos estéticos.
2. Mantener el motor geométrico Python como fuente de verdad; el navegador presenta, controla y visualiza sus resultados.
3. Separar interfaz, estado del proyecto, API, motor CAM y simulador mediante contratos versionados.
4. Cada cambio que afecte a datos existentes debe incluir migración compatible y pruebas de regresión.
5. No desplegar directamente desde la rama de desarrollo. La producción solo recibe versiones probadas y aprobadas.
6. No presentar una simulación 2.5D como simulación volumétrica completa ni como certificación de seguridad de máquina.
7. Mantener límites claros de memoria, tamaño de archivo y concurrencia para el plan de alojamiento actual; diseñar almacenamiento externo antes de superar de forma razonable la capacidad de PostgreSQL.
8. No guardar secretos, archivos .env, contraseñas ni URL de conexión en Git.

## Auditoría inicial de V2.0

La base actual ya contiene:
- FastAPI y PostgreSQL/SQLite.
- Cuentas de profesor/alumno, sesiones, CSRF y control de roles.
- Clases, códigos de incorporación, actividades, entregas, notas y comentarios.
- V-Carve, Z-Depth y NC Studio heredados de LogoRaster V8.6.
- Parser/análisis NC, trayectoria UGS y vista de retirada de material con WebGL2.
- Pruebas pytest de motores, API, cuentas, roles y aula.

Limitaciones documentadas o confirmadas en el código:
- Los proyectos guardan actualmente el texto NC, nombre y modo; no guardan todavía una instantánea completa del espacio CAM ni la imagen fuente y sus parámetros.
- Z-Depth en la API web fuerza actualmente herramienta V-bit, aunque el motor Z-Depth ya contempla fresa plana y esférica.
- La simulación NC web fuerza actualmente V-bit, aunque el kernel de huella tiene parte de la geometría plana/esférica implementada.
- La vista WebGL2 representa el material mediante campo de alturas 2.5D; no resuelve socavados ni colisiones con mordazas, fijaciones y portaherramientas.
- La interfaz contiene panel Inspector, controles duplicados y áreas separadas que deben reorganizarse sin perder herramientas didácticas.
- No hay todavía migraciones versionadas de base de datos ni flujo completo de recuperación de cuenta/verificación de correo.
- El plan PostgreSQL gratuito utilizado para la primera puesta en marcha tiene caducidad; producción necesita una estrategia de persistencia y copias de seguridad independiente del plan temporal.

## Fases de trabajo

### Fase 0 · Seguridad de desarrollo y base de calidad
- Proteger `main` durante la evolución.
- Ejecutar automáticamente pruebas Python y comprobaciones de sintaxis JavaScript en cada cambio.
- Registrar versión de app, motor, esquema de proyecto y API.
- Incorporar migraciones de esquema compatibles antes de ampliar modelos de datos.
- Documentar copia de seguridad, restauración y verificación de salud.

### Fase 1 · Proyecto CAM persistente
- Definir un formato de proyecto versionado: modo, fuente, parámetros CAM, herramienta, bruto, origen, estrategia, NC generado, métricas y miniaturas.
- Guardar y restaurar el estado de V-Carve, Z-Depth y NC Studio; reabrir sin perder las opciones de cálculo.
- Añadir guardado explícito fiable y autosalvado recuperable con indicador de estado y control de conflictos.
- Diseñar almacenamiento de imágenes/archivos con cuotas, hashes, validación de tipo y límites; usar PostgreSQL solo para metadatos/objetos pequeños cuando corresponda.
- Mantener la compatibilidad con los proyectos NC actuales.

### Fase 2 · Herramientas y CAM completo
- Gestor de herramientas compartido con geometría y parámetros explícitos: V-bit (ángulo, punta, diámetro y longitud útil), fresa cilíndrica plana y fresa esférica.
- V-Carve conserva la V-bit como herramienta específica del proceso.
- Z-Depth expone las tres familias y pasa exactamente la herramienta seleccionada al motor de compensación, generación y simulación.
- Metadatos de herramienta y bruto inequívocos en el G-code.
- Biblioteca de herramientas reutilizable por usuario y perfiles de máquina/material configurables, sin imponer límites de profundidad ajenos a la herramienta o a la máquina.

### Fase 3 · NC Studio y simulación
- Editor grande con virtualización, búsqueda, diagnósticos y análisis modal por línea.
- Sincronización de línea NC y movimiento: seguimiento suave durante la reproducción; al pausar, el usuario puede desplazarse manualmente; seguimiento vuelve al reanudar.
- Control de velocidad continuo, estable y ajustable; transporte reproducible: play, pause, paso anterior/siguiente y timeline.
- Simulación de trayectoria estilo UGS y retirada de material con herramienta identificable por sus metadatos.
- Geometría correcta de V-bit, plana y esférica; avisos claros cuando un NC declara parámetros insuficientes o códigos no soportados.
- Aumentar calidad de malla y mejorar navegación, cámara, iluminación, dimensiones y lectura del material.
- Separar con claridad 2.5D, simulación volumétrica futura y comprobaciones de colisión; nunca ocultar sus límites.

### Fase 4 · Experiencia de taller
- Interfaz moderna por áreas/ribbon de trabajo: V-Carve, Z-Depth y NC Studio.
- Gestor de herramientas persistente y contextual; controles visibles según el proceso seleccionado.
- Una sola importación de imagen clara, área de diseño con zoom/pan, rejilla, dimensiones y origen.
- Coordenadas y estado de mecanizado en una zona inferior estable.
- Vistas coherentes en escritorio y tablet; accesibilidad por teclado y mensajes de error accionables.
- Eliminar redundancia visual sin retirar capacidades técnicas.

### Fase 5 · Aula integrada
- Relacionar proyectos completos con clases, actividades y entregas, no solo el texto NC.
- Versiones de entrega, historial, rúbricas, comentarios y revisión del profesor.
- Biblioteca compartida de ejercicios y ejemplos didácticos.
- Progreso por alumno y por clase; permisos, propiedad y privacidad claros.
- Preparar verificación de correo, recuperación de cuenta, política de conservación y exportación/borrado de datos antes de uso institucional.

### Fase 6 · Producción y escalabilidad
- Migraciones Alembic y estrategia de backup/restore ensayada.
- Persistencia fuera de instancias efímeras; almacenamiento de archivos separado de la instancia web.
- Límites de concurrencia CAM, colas o workers según uso real.
- Monitorización, logs sin secretos, límites de carga y pruebas de recuperación.
- Despliegue por etapas con posibilidad de volver a la versión anterior.

## Criterios de aceptación para una versión candidata

- Las pruebas de motores y API pasan.
- Se puede generar V-Carve y Z-Depth y recuperar parámetros/fuente al reabrir proyecto.
- Las tres familias de herramienta se conservan correctamente donde el proceso las admite.
- La simulación no inventa geometría si faltan metadatos; lo avisa.
- El editor y simulador permanecen sincronizados y el usuario puede recuperar el control de desplazamiento manual.
- Los permisos de usuario/clase/proyecto se prueban con profesor y alumno.
- Existe copia de seguridad restaurable y no se depende de un almacenamiento temporal para los proyectos.
- Solo entonces se propone promover la rama a producción.

## Preferencias funcionales a conservar

- V-Carve con geometría V-bit real y compensación dentro del área mecanizable.
- Z-Depth con negro como mayor profundidad y blanco como superficie/offset; rutas optimizadas y desplazamientos vacíos reducidos.
- Herramientas iniciales: V-bit, cilíndrica plana y esférica.
- Simulación que muestre la herramienta utilizada, incluyendo su forma y dimensiones declaradas.
- Editor NC con auto-seguimiento suave solo mientras se reproduce y desplazamiento manual libre al pausar.
- Distribución y uso web sencillos, evitando que el usuario tenga que mantener instaladores locales.
