# LogoRaster Web V3 — Auditoría inicial

Fecha: 2026-12-04
Base auditada: `main`, LogoRaster Web V2.0.0 / Engine V8.6.0
Rama de trabajo: `v3/audit-and-fixes`

## Hallazgos confirmados

### 1. V-Carve: recorte y dimensiones de imagen no sincronizados

- `engine/lr_engine.py::_cropped` aplica el recorte en el motor según umbral e inversión.
- `prepare_mask` utiliza la imagen recortada para calcular la máscara y conservar la proporción.
- En `web/app.js::loadImage`, la interfaz calcula `vAspect` con `img.naturalWidth / img.naturalHeight`, es decir, con la imagen original.
- La interfaz no actualiza la imagen visible ni las dimensiones físicas en función del rectángulo recortado antes de generar el G-code.
- Consecuencia: el marco, la proporción mostrada y la geometría efectiva del mecanizado pueden no coincidir.

Plan: exponer una previsualización/consulta de geometría efectiva que reutilice exactamente el criterio de recorte del motor (EXIF, umbral, inversión y recorte), actualizar el preview y recalcular proporciones/dimensiones sin alterar el comportamiento de origen XY. Añadir pruebas para imágenes con márgenes blancos, inversión, imagen vacía y recorte desactivado.

### 2. Trayectorias: el visor actual es 2D

- `buildTrajectoryCache` y `drawTrajectory` dibujan en Canvas 2D.
- La proyección utiliza exclusivamente X e Y; Z solo aparece como lectura numérica.
- No hay cámara, profundidad visual ni navegación 3D en la vista de trayectorias.

Plan: implementar una vista 3D real de movimientos G0/G1 con X/Y/Z, cámara orbital, zoom y pan; distinguir corte, rápidos y movimientos no cortantes; evitar unir movimientos discontinuos; sincronizar el cursor de herramienta y el movimiento activo con la reproducción y el editor. Mantener una vista superior 2D como alternativa útil.

### 3. Material 3D: existe WebGL2, pero requiere robustez

- `web/stock3d.js` construye una malla WebGL2 de campo de alturas y contiene controles de órbita, pan y zoom.
- `Stock3D.load` reemplaza la referencia a la malla y reinicia la cámara, pero no libera explícitamente los buffers/VAO anteriores.
- `calculateStock` calcula el material, carga el modelo y cambia después a la pestaña de material. El orden de visibilidad y el tamaño del canvas deben comprobarse en el navegador.
- La simulación del backend (`simulate_stock_removal`) es 2.5D por campo de alturas, no una simulación volumétrica con socavados ni detección de colisiones.

Plan: corregir ciclo de vida de WebGL, liberar recursos GPU, controlar el tamaño real del canvas al mostrar la pestaña, mantener eventos de puntero robustos, asociar cada resultado a una revisión del NC y descartar respuestas obsoletas si el usuario cambia el programa durante el cálculo. Añadir botón de actualizar/recalcular claro y estado de modelo sincronizado.

## Orden de trabajo propuesto

1. Reproducir y corregir el flujo de recorte V-Carve, con pruebas automatizadas.
2. Corregir el ciclo de vida del visor de material y su actualización.
3. Crear el visor de trayectorias 3D y sincronizarlo con la simulación.
4. Revisar usabilidad: jerarquía de controles, paneles contextuales, estados vacíos, feedback de cálculo y navegación.
5. Ejecutar pruebas de regresión de motores, API, autenticación, proyectos y frontend antes de integrar.

## Reglas de seguridad del desarrollo

- No modificar `main` directamente.
- No tocar secretos, variables de entorno ni datos de producción.
- No ejecutar migraciones destructivas ni modificar datos de usuarios.
- Mantener V-Carve, Z-Depth, NC Studio, metadatos de herramienta y comportamiento de coordenadas.
- Cada corrección debe tener prueba o procedimiento de verificación.
- No declarar una simulación como volumétrica: documentar claramente el alcance 2.5D hasta que exista un motor volumétrico real.
- Integrar en producción solo después de revisar el diff y validar las pruebas.

## Pendiente de verificación en navegador

- Reproducir el recorte con varias imágenes reales y comprobar la coincidencia entre preview, dimensiones, origen y G-code.
- Comprobar órbita/pan/zoom del stock en Chrome y Edge, tras primer cálculo y tras varios recálculos.
- Confirmar que el último resultado calculado siempre corresponde al texto NC actual.
- Medir memoria GPU después de recalcular repetidamente.
- Comprobar rendimiento con programas largos.
