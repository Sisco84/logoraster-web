# LogoRaster Web 3.1 · Estado de desarrollo

Última revisión: 10 de diciembre de 2026.

## Estado de integración

- main es la rama de producción y Render despliega automáticamente desde ella.
- Las mejoras se integran mediante Pull Request y GitHub Actions; no se anuncia una versión como publicada hasta que Render confirma el estado live.
- El estado histórico de la rama v3.0-dev no sustituye la inspección de main.
- PRs recientes integradas: #106–#115 (contraste de controles, mejoras de memoria CAM, simulación y entregas CAM/NC versionadas en Aula); #116 documentación de entregas; #117 biblioteca de herramientas sincronizada por cuenta; #118 contraste de interruptores en tema claro; #119 documentación; #120 revisiones de proyectos y protección de conflictos; #121 autosalvado cloud; #122 recuperación local IndexedDB; #123 actualización de hoja de ruta; #124 recuperación previa a la generación NC; #125 buffers tipados preasignados para la simulación WebGL; #129 límites y descompresión incremental de checkpoints; #131 cobertura física y limpieza residual de línea central V-Carve; #132 rondas adaptativas de limpieza residual V8.7.2; #133 actualización de estado y hoja de ruta; #134 mapa visual de restos estimados; #135 documentación del diagnóstico visual; #136 clasificación de componentes residuales V8.7.3; #137 documentación de la clasificación; #138 optimización de memoria del clasificador residual; #139 documentación de rendimiento; #140 regresión de sensibilidad a geometría V-bit; #141 límite de profundidad efectiva del clasificador V8.7.4; #142 documentación; #143 filtro de pasadas sin ganancia V8.7.5; #146 barridos locales para bolsillos residuales V8.7.6.
- Las PR #106–#115 completaron CI con éxito. El commit `59d2ba3` (#115) está confirmado `live` en Render; servicio activo y evento `deploy_ended` succeeded.
- PR #131 completó CI con 355 pruebas superadas y 15 omitidas; PR #132 con 356 superadas y 15 omitidas; PR #133 con 356 superadas y 15 omitidas; PR #134 con 359 superadas y 15 omitidas; PR #135 con 359 superadas y 15 omitidas; PR #136 y #137 con 361 pruebas superadas y 15 omitidas; PR #138 y #139 con 362; PR #140 con 363; PR #141 con 364 pruebas superadas, todas con 15 omitidas. Todas están integradas en `main`. El despliegue actual de estas versiones aún no está confirmado por Render.

## Funcionalidades completadas en main

- V-Carve (motor V8.7.6 en `main`; propuesta V8.7.7 en revisión) con compensación geométrica V-bit y previsualización alineada con el área mecanizable. El contorneado central usa muestras XY físicas, elimina rondas que no mejoran la cobertura y añade barridos locales alternados para bolsas residuales accesibles. Cada carril mantiene una profundidad constante conservadora que coincide con el movimiento XY emitido; el paso entre carriles se adapta a la profundidad segura mínima de cada componente y se generan carriles subpíxel cuando la herramienta es más estrecha que la cuadrícula; los carriles rectos se compactan a dos extremos; el presupuesto conjunto se limita a 8.000 trazados y 75.000 puntos. La vista roja/ámbar y el diagnóstico de profundidad efectiva se mantienen; la API y el NC incluyen métricas de los barridos.
- Z-Depth con herramientas V-bit, plana y esférica; trayectorias optimizadas y metadatos NC.
- NC Studio: análisis modal de G-code, reproducción sincronizada, velocidades ajustables, trayectoria 2D/3D y simulación de retirada de material 2.5D.
- Simulación de material con control de herramienta, dimensiones del bruto, resolución, cámara navegable y reproducción a partir de checkpoints.
- Biblioteca local de herramientas y perfiles de corte por material; su aplicación a CAM es explícita y no reescribe el NC automáticamente.
- Proyectos con snapshot versionado, parámetros, origen, G-code e imagen fuente opcional; restauración, aislamiento por propietario, revisión optimista y rechazo de escrituras obsoletas (HTTP 409). Los proyectos ya guardados se autosalvan tras cambios; los borradores locales se guardan en IndexedDB por cuenta y pueden recuperarse tras una interrupción.
- Aula con cuentas, roles, clases, actividades y entregas CAM/NC versionadas, con historial inmutable y revisión del profesor. Biblioteca de herramientas sincronizable entre dispositivos con subida/restauración explícita y control de conflictos.
- Mejoras de rendimiento en buffers WebGL, memoria de barridos y codificación de checkpoints; cancelación de cálculos obsoletos.
- Controles de modo claro reforzados, incluidos los toggles de Mantener proporción y Recortar márgenes.

## Límites actuales

- La simulación de material es 2.5D por campo de alturas. No representa socavados y no detecta colisiones con mordazas, fijaciones, husillo o máquina.
- La cobertura residual y su clasificación son estimaciones geométricas sobre una máscara raster. La clasificación rojo/ámbar se realiza por componente conectado: rojo significa que hay un eje continuo viable detectable, no que cada píxel del componente vaya a desaparecer; ámbar indica que no se detecta un eje seguro con la herramienta, profundidad efectiva y profundidad mínima actuales. Si la profundidad efectiva es inferior a 0,03 mm, ningún componente se presenta como limpiable. Los barridos locales V8.7.6 mejoran bolsas anchas; la validación física en material de descarte sigue pendiente, especialmente para los casos donde la rasterización clasifica restos como accesibles.
- La recuperación local guarda borradores de V-Carve/Z-Depth con imagen y parámetros incluso antes de generar NC, además de programas NC editados. Los borradores IndexedDB son por navegador y cuenta; no sustituyen la sincronización cloud. Los cambios de parámetros/origen marcan el NC como pendiente de regeneración y pausan el autosalvado cloud hasta que vuelva a generarse.
- Las entregas CAM/NC completas ya se conservan por versión, con NC, modo, parámetros, origen e imagen fuente opcional. Siguen pendientes rúbricas configurables, comparación de versiones y progreso por alumno/clase.
- El esquema de base de datos usa migraciones aditivas propias; falta incorporar Alembic de forma completa.
- El autosalvado y la recuperación local de proyectos ya están integrados. Siguen pendientes la resolución interactiva de conflictos (comparar/mezclar versiones), verificación de correo y recuperación de cuenta.
- Faltan una estrategia de backups/restauración probada y una solución de almacenamiento externo duradero para archivos a mayor escala.
- Hay que realizar pruebas funcionales visuales en navegadores reales, especialmente en móvil/tablet y con cargas grandes.

## Próximas prioridades verificadas

1. Finalizar la ronda de pruebas funcionales de interfaz, incluidos los dos interruptores del modo claro.
2. Consolidar el gestor Ribbon y el panel contextual de herramientas sin retirar controles avanzados.
3. Mejorar la fluidez de WebGL y la carga/reproducción de checkpoints en equipos modestos.
4. Añadir comparación de versiones y resolución guiada de conflictos de proyectos.
5. Incorporar rúbricas configurables y progreso de Aula.
7. Introducir Alembic y ensayar backup/restore de PostgreSQL; preparar almacenamiento externo para imágenes.
8. Completar recuperación de cuenta y verificación de correo antes de despliegue institucional.

## Seguridad de máquina

El G-code debe validarse en el control real y probarse en vacío. La simulación 2.5D no certifica seguridad ni comprueba colisiones reales.
