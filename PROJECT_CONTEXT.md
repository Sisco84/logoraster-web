# LogoRaster Web — contexto compartido del proyecto

> Documento vivo para que cualquier asistente o colaborador pueda retomar el trabajo sin depender del historial de un chat. Actualizarlo cuando cambien arquitectura, decisiones, estado de producción o prioridades.
>
> Última revisión: 2026-12-08

## 1. Identidad y objetivo

- Repositorio: https://github.com/Sisco84/logoraster-web
- Rama de producción: `main`
- Aplicación pública: https://logoraster-web.onrender.com
- Servicio Render de producción: `srv-dc8v4mt9el5s739cievg`
- Base de datos Render: PostgreSQL `logoraster-db` (plan Free, almacenamiento indicado: 1 GB).
- Objetivo: aplicación web CNC/CAM integral para uso profesional y educativo, con V-Carve, Z-Depth, NC Studio, simulación, biblioteca de herramientas y aprendizaje de código CNC.

No asumir que `logoraster.onrender.com` es el dominio operativo: la URL pública confirmada es `https://logoraster-web.onrender.com`.

## 2. Estado actual verificado (2026-12-08)

- main contiene el desarrollo de V3 integrado mediante PR; no tratar el estado histórico de la rama v3.0-dev como fuente de verdad.
- Producción usa https://logoraster-web.onrender.com y el servicio Render srv-dc8v4mt9el5s739cievg. Comprobar siempre el commit y estado live antes de afirmar que una entrega está publicada.
- PRs recientes integradas y con CI correcta: #106–#115 mejoras de contraste, memoria CAM, simulación y entregas Aula; #116 documentación; #117 biblioteca de herramientas sincronizada por cuenta; #118 contraste de interruptores; #119 documentación; #120 revisiones de proyecto y control de conflictos; #121 autosalvado cloud; #122 recuperación local IndexedDB; #123 actualización de hoja de ruta; #124 recuperación previa a la generación NC; #125 buffers tipados preasignados para geometría WebGL; #126 documentación; #127 indicador de regeneración NC.
- Los proyectos admiten snapshot de parámetros/orígenes, G-code e imagen fuente opcional con validación, hash y cuotas. Cada proyecto tiene revisión optimista; las escrituras obsoletas devuelven HTTP 409. Los proyectos guardados se autosalvan tras cambios. IndexedDB conserva borradores por cuenta y permite recuperar tras una interrupción; si la revisión cloud cambió, el borrador se abre como copia independiente.
- Z-Depth admite V-bit, plana y esférica; NC Studio usa metadatos o selección explícita para la geometría de simulación.
- La biblioteca de herramientas y perfiles de corte se sincroniza manualmente entre dispositivos desde la cuenta. La recuperación IndexedDB de proyectos es local al navegador y por cuenta; ya cubre imágenes y parámetros CAM antes de generar NC, además de los programas editados. Los cambios CAM marcan el NC como pendiente de regeneración, muestran un aviso visible en NC Studio y pausan el autosalvado cloud hasta regenerar.
- La simulación de material sigue siendo 2.5D y no detecta socavados ni colisiones. PR #125 preasigna buffers tipados para paredes y base del bruto, reduciendo arrays JS temporales sin sacrificar detalle.
- El Aula ya permite entregar proyectos CAM/NC completos; cada nueva entrega conserva la anterior y el profesor puede recuperar una versión con su NC, snapshot e imagen. Cuotas por alumno: 100 MB NC/parámetros y 100 MB imágenes; máximo 50 versiones por entrega.
- La biblioteca NC de herramientas se sincroniza manualmente por cuenta con perfiles de corte por material, validación de geometría, revisiones atómicas y conflicto HTTP 409 ante versiones obsoletas; localStorage sigue como fallback sin conexión.
- En el tema claro, los interruptores de vista previa de V-Carve se han reforzado con pista teal + marca ✓ cuando están activos, pista gris + guion cuando están inactivos y foco de teclado visible (PR #118).
- Existen migraciones aditivas propias; todavía no Alembic completo ni un procedimiento de backup/restore ensayado.

## 3. Funcionalidades incorporadas (referencia histórica)

### CAM
- Motores V-Carve y Z-Depth basados en los motores Python de LogoRaster V8.6.
- V-Carve: vista de imagen y mapa de profundidad Z; motor geométrico V-bit real, mapa de profundidad por distancia a bordes y geometría de herramienta.
- En el mapa V-Carve: blanco = superficie/no mecanizado, grises = profundidad intermedia, negro = profundidad máxima. La geometría barrida nunca debe salirse de la región mecanizable/dibujo objetivo.
- Recorte automático de márgenes blancos exteriores para V-Carve Depth Z, conservando zonas blancas interiores.
- Rejilla métrica y marcadores independientes de origen XY y centro geométrico.
- Hover en vista de profundidad con coordenadas XYZ.
- Diagnóstico de fabricabilidad V-Carve: área, profundidad máxima, anchura, detalle mínimo P5, pérdida de huecos negativos, márgenes y avisos. Estado APTO / REVISAR / NO RECOMENDADO. Acordeón cerrado por defecto.
- Superposición opcional de la trayectoria V-Carve generada sobre la imagen y mapa de profundidad; proteger contra parámetros CAM obsoletos.
- En Z-Depth: negro = profundidad máxima, blanco = Z0/superficie; mantener compensación geométrica según herramienta y optimización de recorridos.
- Los perfiles de herramienta/material se aplican explícitamente a CAM desde la biblioteca. No se aplican silenciosamente ni generan NC automáticamente. El usuario debe revisar y pulsar Generar.
- Aplicación de perfil a CAM: V-Carve exige V-bit; Z-Depth admite V-bit, plana y esférica. Se mapean únicamente campos con equivalencia real; informar de los omitidos. No inventar conversión de profundidad de pasada ni RPM donde no hay campo.

### NC Studio
- Editor NC, análisis y simulación sincronizada.
- Subconjunto documentado de fresado ISO de 3 ejes: G0/G1; arcos G2/G3 G17/G18/G19 (XY/XZ/YZ) aproximados, incluidos arcos helicoidales; ciclos G73/G81/G82/G83 expandidos a movimientos G0/G1 para trayectoria; parámetros modales básicos R/Z/Q/P/L y retornos G98/G99. La expansión conserva el número de línea NC fuente.
- Biblioteca de tutoriales prácticos ISO: preparación modal, contorno absoluto, movimientos incrementales, arcos y ciclos de taladrado. Los ejemplos reemplazan el editor solo tras confirmación; el progreso se guarda localmente en el navegador (no sincronizado con cuenta).
- G82 registra una advertencia de permanencia P, pero la pausa aún no se suma al tiempo de simulación. G73/G83 usan 0,254 mm como aproximación visual de retirada/reentrada; la distancia real puede diferir según control. La expansión limita ciclos extremos para proteger el rendimiento. G84-G89, macros, subprogramas, sondeo, offsets/controladores, compensaciones y otros ciclos quedan fuera de la geometría actual.
- Trayectorias XY 2D y XYZ 3D, con movimientos rápidos y de corte diferenciados.
- Segmentos ya ejecutados resaltados en cian; marcador/posición interpolados durante reproducción.
- Seguimiento automático suave de línea actual en editor durante reproducción; scroll manual permitido al pausar y seguimiento reanudado al continuar.
- Zoom/paneo 2D centrado en cursor; zoom/orbitación 3D; en móvil, pinch zoom 2D/3D y gestos táctiles.
- Controles de reproducción: un botón alterna play/pause.
- Simulación de retirada de material 2.5D por campo de alturas. No representa socavados.
- Malla de material 3D con presets Rápida 1,2 mm, Equilibrada 0,8 mm, Detalle fino 0,4 mm y Personalizada. Límite del motor: 150.000 celdas; se informa del paso efectivo si el límite obliga a aumentarlo.
- Biblioteca didáctica de 83 referencias: 52 G, 16 M y 15 palabras/direcciones; ejemplos insertables en el editor NC.
- Biblioteca local de herramientas: V-bit 30/60/90/120°, fresas planas, esféricas y perfiles personalizados. Los perfiles se guardan en localStorage del navegador; no se sincronizan en nube.
- Herramienta seleccionada puede modificar la geometría de simulación, no el G-code.
- Los ejemplos insertados muestran aviso para revisar unidades, origen, herramienta y seguridad.
- El tutorial carga ejemplos completos solo después de confirmación, para no sobrescribir accidentalmente código del alumno.

### Acceso, usuarios y aula
- Autenticación, roles profesor/alumno, clases, invitaciones, actividades, entregas y feedback.
- Invitado/guest permite usar CAM y NC Studio, no equivale a cuenta con funciones de aula/proyectos cloud.
- Revisar README.md para los detalles de instalación, variables, API y límites de la versión desplegada.

## 4. Decisiones de ingeniería que no se deben romper

1. **No degradar los motores geométricos heredados.** Para V-Carve, conservar el motor V8.6 y `engine/geometry_v5.py` / `build_vbit_depth_map(...)` como referencia geométrica. No sustituir por una aproximación visual.
2. **La previsualización debe corresponder al NC generado.** Evitar mapas/overlays obsoletos cuando cambien parámetros CAM o la imagen.
3. **No modificar silenciosamente el G-code del usuario.** Aplicar perfiles, insertar ejemplos o cambiar geometría debe ser una acción explícita y explicada.
4. **No inventar equivalencias de parámetros.** Si un campo no existe en el modo elegido, mostrarlo como no aplicado.
5. **No presentar la simulación 2.5D como verificación completa de seguridad.** No detecta socavados ni colisiones con mordazas, fijaciones o portaherramientas.
6. **No asumir dialecto CNC universal.** G/M codes dependen del control (GRBL, Fagor, Fanuc, LinuxCNC, Siemens, etc.). Declarar qué se interpreta, qué se simula y qué solo se documenta.
7. **No cambiar límites de profundidad, avances, geometría o parámetros de seguridad por intuición.** Mantener el comportamiento funcional existente; cualquier cambio CNC debe justificarse con pruebas.
8. **Rendimiento/memoria:** la simulación 3D de material tiene actualmente un límite de 150.000 celdas. No eliminarlo sin medir consumo y proteger equipos modestos/móviles.

## 5. Hardware y caso de uso de referencia

- CNC del usuario: Genmitsu 4030 V2 Pro.
- Material de pruebas habitual: contrachapado de abedul.
- Tamaño objetivo recurrente de grabado: 250 × 250 mm.
- Herramientas: V-bit, fresa cilíndrica plana y fresa esférica.
- Prioridad: trayectorias y tiempos razonables, precisión geométrica y seguridad explícita. No asumir velocidades máximas de máquina sin datos medidos.
- El usuario prefiere distribución portable para la aplicación de escritorio; la versión web debe funcionar bien en móvil y escritorio.

## 6. Reparto de trabajo recomendado: Claude + ChatGPT

### Claude — interfaz, estética y experiencia de uso
- Auditoría visual de toda la aplicación.
- Sistema visual, jerarquía, tipografía, color, espaciado y consistencia.
- Responsive/mobile-first, paneles, navegación, controles táctiles, accesibilidad y microinteracciones.
- Mejoras de presentación y usabilidad sin cambiar la semántica ni el comportamiento CNC.
- Antes de editar, revisar el estado real de `main` y este documento.

### ChatGPT — ingeniería CNC y validación técnica
- Geometría CAM, V-Carve, Z-Depth, compensación real de herramientas.
- Generación y optimización de recorridos, reducción de movimientos en vacío y tiempo de mecanizado.
- Interpretación G-code, simulación de trayectorias, retirada de material y consistencia entre CAM/NC.
- Backend, rendimiento, seguridad, pruebas de regresión e integración técnica.

### Trabajo conjunto
- No asumir que un modelo es mejor que el otro por identidad. Comparar resultados mediante casos de prueba: precisión geométrica, longitud/tiempo de recorrido, movimientos en vacío, calidad visual, rendimiento y seguridad.
- Evitar que ambos editen simultáneamente los mismos archivos.
- Coordinar cambios que afecten a contratos entre frontend/backend, estado global, HTML IDs, CSS selectors, APIs o formatos de datos.
- Claude no debe desplegar ni integrar directamente en producción sin coordinación explícita. La integración final se realiza mediante PR revisada y CI.
- Si Claude trabaja en un branch separado, compartir nombre del branch y PR para revisar conflictos antes de integrar.

## 7. Flujo de trabajo GitHub / producción

- Repositorio único: `Sisco84/logoraster-web`.
- `main` es la rama de producción; Render despliega automáticamente desde `main`.
- Trabajar en ramas descriptivas; abrir PR hacia `main`.
- Ejecutar CI/pruebas relevantes y revisar los cambios antes de merge.
- Evitar crear servicios Render adicionales o previews públicos salvo autorización expresa.
- Después del merge, consultar Render y esperar estado `live`; revisar logs/health y solo entonces anunciar publicación.
- No guardar secretos, contraseñas, tokens ni claves API en Git, issues, PRs o este documento. Usar variables de entorno/secretos de Render.
- No reescribir historial ni forzar pushes a `main`.

## 8. Prioridades pendientes / próximas líneas de trabajo

1. Pruebas visuales reales de los flujos principales, incluidos estados activo/inactivo de toggles en modo claro y uso móvil/tablet.
2. Completar la interfaz Ribbon de V-Carve, Z-Depth y NC Studio, con gestor contextual/persistente de herramientas sin retirar las funciones avanzadas.
3. Seguir optimizando la carga, memoria y fluidez de la simulación WebGL en equipos modestos, sin reducir fidelidad ni superar límites de memoria.
4. Implementar autosalvado recuperable y control de conflictos en proyectos.
6. Añadir comparación de versiones, rúbricas configurables y progreso por alumno/clase en Aula.
7. Completar Alembic, estrategia de copias de seguridad y restauración ensayada, y almacenamiento externo duradero para archivos.
8. Completar recuperación de cuenta y verificación de correo antes de un uso institucional.
9. Ampliar dialectos/ciclos NC solo con documentación y pruebas geométricas por control; no asumir compatibilidad ISO universal.

## 9. Cómo retomar el proyecto en una sesión nueva

Al comenzar:
1. Leer este archivo y `README.md`.
2. Consultar el estado de `main`, PR abiertas, últimos workflows y último deploy Render.
3. No dar por hecho que las prioridades anteriores siguen pendientes: verificar primero.
4. Identificar qué archivos toca el trabajo propio y comprobar si Claude u otro colaborador trabaja en ellos.
5. Proponer un cambio acotado, implementarlo en una rama, añadir pruebas y abrir PR.
6. Actualizar este documento cuando el estado o las decisiones cambien.

## 10. Mensaje de arranque para Claude

Lee `PROJECT_CONTEXT.md` y `README.md` completos antes de tocar código. Trabaja principalmente en UI/UX, estética y responsive, manteniendo intacta la lógica CNC salvo coordinación expresa. Comprueba el estado actual de `main` y PR abiertas; no asumas que este documento sustituye la inspección del código. Trabaja en tu propia rama, evita editar los mismos archivos que otro colaborador y abre PR con capturas/notas de cambios y pruebas realizadas. No despliegues ni hagas merge directamente. Si detectas un problema técnico de geometría, generación NC o simulación, documenta el caso reproducible y coordínalo antes de cambiarlo.


### G2/G3 multi-turn extension (2026-12-05)
- The trajectory parser supports `P` as a total-turn count in G17/G18/G19 using a LinuxCNC-style convention; valid integer range 1–32.
- `P>1` requires center format I/J/K; R-format multi-turn arcs are rejected. P is a count and is never scaled by G20/G21.
- This is a simulator profile, not a universal ISO/controller guarantee. The NC inspector and tutorial explain the compatibility caveat.


### Timed dwell events (2026-12-05)
- `Move` represents stationary G4 events with `dwell_seconds`; Python and browser playback timelines include them and `/api` serializes the duration.
- Direct G4 supports a single positive `P` up to 3600 seconds. The educational profile interprets P in seconds, LinuxCNC-style; verify the physical controller.
- G82 P dwell is emitted by the canned-cycle expander as G4 at the hole bottom, before retract, so playback and the NC time estimate include it. Modal repeated G82 holes retain the P dwell.
- G73/G83 retract/re-entry geometry remains a documented 0.254 mm visual approximation.


### CAM image setup and XY references (2026-12-05)
- Importing a new image in V-Carve or Z-Depth sets the workpiece height to 180 mm and calculates X width from the source image aspect ratio, regardless of the keep-ratio toggle. Users can then edit dimensions normally.
- V-Carve and Z-Depth V-bit angle default to 90 degrees; importing a new image reapplies that angle. Other Z-Depth tool families remain selectable.
- The orange dot identifies the geometric centre of the source image independently of the selected machining origin. A separate amber/cyan-highlighted crosshair and `X0 Y0` label identifies a non-central active origin; when the origin is at the centre, the orange dot is also X0/Y0.
- The optional V-Carve grid includes signed coordinate reference labels every 50 mm along the upper and left edges, measured from the selected XY origin.
- The implementation is in `web/app.js`; `web/style.css` is untouched.
