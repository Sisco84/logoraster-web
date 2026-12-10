# LogoRaster Web 3.0 · Plan de evolución

Estado: evolución integrada progresivamente en main mediante PR y CI. Varias fases de V3 ya están en producción; este documento describe la arquitectura objetivo y las tareas todavía pendientes. No asumir que una fase completa implica que todos sus criterios de aceptación estén satisfechos.

## Objetivo

Convertir LogoRaster Web en una aplicación CAM/CNC completa, profesional y educativa, preservando las capacidades útiles de LogoRaster V8 y ampliándolas para el navegador. El aula, el taller CAM y NC Studio deben formar un único entorno, no productos separados.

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
- V-Carve, Z-Depth y NC Studio del motor LogoRaster V8; el motor CAM V-Carve está en V8.7.5.
- El contorneado central de V-Carve detecta celdas que la huella física de la V-bit no cubre por completo y añade limpieza residual con presupuesto adaptativo de 3–8 rondas y descarta aquellas que no mejoran la cobertura; la rama V8.7.6 incorpora barridos locales solapados para bolsas accesibles que aún queden. La vista de diseño muestra los componentes residuales como capa roja/ámbar activable, alineada con la imagen y separada de la trayectoria NC: rojo si el componente contiene un eje continuo seguro detectable; ámbar si no lo encuentra con la herramienta, profundidad efectiva y profundidad mínima actuales. Con profundidad efectiva inferior a 0,03 mm ningún residuo se etiqueta como limpiable. Es una clasificación raster por componente, no una simulación volumétrica. El clasificador reutiliza un único búfer de distancia para contener el pico de memoria.
- Parser/análisis NC, trayectoria UGS y vista de retirada de material con WebGL2.
- Pruebas pytest de motores, API, cuentas, roles y aula.

Estado real en main (auditoría 2026-12-10):
- Los proyectos privados admiten instantánea versionada, imagen original y restauración. Los proyectos ya guardados se autosalvan; IndexedDB conserva borradores locales por cuenta y el servidor impide sobrescrituras con revisiones obsoletas. La biblioteca de herramientas ya puede sincronizarse por cuenta/dispositivo con subida y restauración explícita. Pendiente: interfaz para comparar y resolver conflictos de edición.
- Z-Depth web admite V-bit, fresa plana y fresa esférica; el tipo elegido se transmite al generador y se incorpora a los metadatos NC.
- NC Studio obtiene la geometría de herramienta de los metadatos o de una selección explícita; la simulación 2.5D muestra V-bit, plana y esférica. No equivale a simulación volumétrica.
- La biblioteca conserva modelos y perfiles por material en el navegador y ya dispone de sincronización por cuenta/dispositivo; su aplicación al mecanizado sigue siendo explícita.
- WebGL2 representa el material mediante campo de alturas 2.5D; no resuelve socavados ni colisiones con mordazas, fijaciones y portaherramientas.
- La interfaz Aether incorpora navegación, vistas y controles mejorados, pero el rediseño completo por Ribbon y el gestor contextual persistente entre modos siguen pendientes.
- Hay migraciones aditivas propias para cambios de esquema, pero todavía no un flujo Alembic completo. También faltan recuperación de cuenta y verificación de correo.
- El despliegue actual usa Render y PostgreSQL; siguen pendientes una estrategia propia de backups/restauración ensayada y almacenamiento externo de archivos para crecer con seguridad.

## Fases de trabajo

### Fase 0 · Seguridad de desarrollo y base de calidad
- Proteger `main` durante la evolución.
- Ejecutar automáticamente pruebas Python y comprobaciones de sintaxis JavaScript en cada cambio.
- Registrar versión de app, motor, esquema de proyecto y API.
- Incorporar migraciones de esquema compatibles antes de ampliar modelos de datos.
- Documentar copia de seguridad, restauración y verificación de salud.

### Fase 1 · Proyecto CAM persistente
- [x] Instantánea de parámetros y orígenes, G-code, imagen fuente opcional y metadatos de imagen con validación y hash.
- [x] Guardar, listar, abrir y borrar proyectos con aislamiento por propietario y cuotas.
- [x] Restaurar la imagen y los controles CAM al abrir un proyecto V-Carve/Z-Depth.
- [x] Mantener compatibilidad con proyectos NC sin imagen y con clientes API antiguos.
- [x] Añadir autosalvado cloud con indicador de estado para proyectos existentes.
- [x] Añadir recuperación local IndexedDB por cuenta tras interrupciones, incluidas imágenes y parámetros previos a la generación NC.
- [x] Añadir revisiones optimistas y bloqueo de escrituras obsoletas (HTTP 409).
- [ ] Añadir interfaz de comparación/recuperación asistida para resolver conflictos.
- [x] Vincular el proyecto CAM completo a actividades y entregas de Aula, con historial inmutable y revisión por el profesor.
- [ ] Diseñar almacenamiento externo y versionado de objetos antes de superar de forma razonable la capacidad de PostgreSQL.

### Fase 2 · Herramientas y CAM completo
- [x] Biblioteca local con V-bit, plana y esférica y geometría explícita.
- [x] V-Carve mantiene V-bit como herramienta específica.
- [x] Z-Depth expone las tres familias y transmite la herramienta seleccionada al motor.
- [x] NC Studio interpreta metadatos y permite seleccionar herramienta para la simulación.
- [x] Perfiles de corte por material aplicables expresamente a los campos que existen en cada modo, informando de los omitidos.
- [x] Sincronizar la biblioteca por cuenta/dispositivo con subida/restauración explícita y control de revisiones.
- [x] Limpieza residual del contorneado central: cobertura física de celdas, conservación de pequeñas islas y presupuesto adaptativo de rondas; mantener pruebas de que la V-bit no sale del trazo.
- [x] Clasificar los componentes residuales en «eje seguro detectable» y «sin eje seguro con la herramienta actual», con capa visual roja/ámbar y recuentos en la respuesta CAM.
- [x] Incorporar la profundidad geométrica efectiva al diagnóstico; impedir marcas de limpieza viable por debajo del mínimo de 0,03 mm admitido por el generador.
- [x] Descartar rondas de limpieza sin ganancia física de cobertura para evitar movimientos NC sin retirada demostrable.
- [x] Añadir barridos locales solapados para bolsas residuales accesibles, con profundidad constante conservadora, presupuesto global y validación de cobertura antes de emitir NC.
- [ ] Validar en material de descarte los barridos locales solapados propuestos en V8.7.6 para bolsas residuales accesibles.
- [ ] Convertirla en un gestor persistente contextual entre modos.
- [ ] Ampliar perfiles de máquina/material con datos trazables y límites físicos reales; no inventar avances ni profundidades.

### Fase 3 · NC Studio y simulación
- [x] Editor, búsqueda/diagnóstico, análisis modal y línea fuente de movimientos.
- [x] Seguimiento de línea durante reproducción y control manual al pausar.
- [x] Reproducción continua, pasos, timeline y velocidad ajustable.
- [x] Trayectoria 2D/3D y retirada de material 2.5D mediante WebGL2, con cámara navegable y control de calidad de malla.
- [x] Geometría de herramienta V-bit, plana y esférica cuando hay parámetros suficientes; avisos explícitos cuando faltan.
- [ ] Seguir mejorando fidelidad visual, rendimiento y adaptación de resolución, conservando el límite de memoria.
- [x] Mostrar sobre la vista de diseño un mapa/overlay de las celdas residuales estimadas del contorneado central, alineado con la imagen y conmutador independiente de la trayectoria NC.
- [x] Distinguir por componente conectado los restos con un eje seguro detectable de las zonas sin eje seguro con la V-bit y profundidad mínima actuales.
- [ ] Validar físicamente las pasadas y la clasificación en material de descarte; la estimación raster no garantiza la eliminación completa de restos.
- [ ] Mantener diferenciadas la simulación 2.5D, la futura simulación volumétrica y la comprobación de colisiones.

### Fase 4 · Experiencia de taller
- Interfaz moderna por áreas/ribbon de trabajo: V-Carve, Z-Depth y NC Studio.
- Gestor de herramientas persistente y contextual; controles visibles según el proceso seleccionado.
- Una sola importación de imagen clara, área de diseño con zoom/pan, rejilla, dimensiones y origen.
- Coordenadas y estado de mecanizado en una zona inferior estable.
- Vistas coherentes en escritorio y tablet; accesibilidad por teclado y mensajes de error accionables.
- Eliminar redundancia visual sin retirar capacidades técnicas.

### Fase 5 · Aula integrada
- [x] Relacionar proyectos CAM completos con actividades y entregas, además del texto NC.
- [x] Versiones inmutables de entrega, selector de historial y apertura de una revisión por parte del profesor.
- [x] Comentarios y notas por entrega; una nueva entrega invalida la devolución anterior para evitar que se aplique a otra revisión.
- [ ] Biblioteca compartida de ejercicios y ejemplos didácticos.
- [ ] Progreso por alumno y por clase; permisos, propiedad y privacidad claros.
- [ ] Preparar verificación de correo, recuperación de cuenta, política de conservación y exportación/borrado de datos antes de uso institucional.
- [ ] Añadir comparación de diferencias entre versiones y rúbricas configurables.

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
- Para validar el contorneado: comparar la vista de restos estimados, revisar el NC y hacer una prueba en material de descarte con la fresa y parámetros reales; no asumir que 0 celdas residuales equivale a garantía absoluta.

## Preferencias funcionales a conservar

- V-Carve con geometría V-bit real y compensación dentro del área mecanizable. El modo de línea central debe limpiar los restos interiores detectables, sin invadir el trazo; la cobertura de software no sustituye una prueba de corte real.
- Z-Depth con negro como mayor profundidad y blanco como superficie/offset; rutas optimizadas y desplazamientos vacíos reducidos.
- Herramientas iniciales: V-bit, cilíndrica plana y esférica.
- Simulación que muestre la herramienta utilizada, incluyendo su forma y dimensiones declaradas.
- Editor NC con auto-seguimiento suave solo mientras se reproduce y desplazamiento manual libre al pausar.
- Distribución y uso web sencillos, evitando que el usuario tenga que mantener instaladores locales.
