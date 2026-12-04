# LogoRaster Web V3 — Auditoría y ejecución técnica

Fecha de referencia: 4 de diciembre de 2026  
Rama de desarrollo: \`v3/audit-and-fixes\`  
Producción: se conserva en \`main\`; no se modifica desde esta rama.

## Hallazgos confirmados en la base V2.0.0 / Engine V8.6.0

1. **V-Carve:** la interfaz utilizaba la proporción de la imagen original mientras el motor recortaba los márgenes según umbral e inversión. El marco podía no representar la geometría efectiva del mecanizado.
2. **Trayectorias:** la vista de NC Studio proyectaba únicamente X/Y; Z se limitaba a una lectura numérica.
3. **Stock 3D:** la detección de disponibilidad podía adquirir el contexto WebGL sin inicializar shaders. El cargador no liberaba las mallas anteriores.
4. **Sincronización:** un cálculo de material NC que acabara después de editar o sustituir el programa podía presentar un resultado obsoleto.

## Correcciones incluidas en esta iteración

- Compartir el mismo helper de imagen efectiva entre el motor y una nueva consulta autenticada \`POST /api/vcarve/geometry\`.
- Previsualizar el recorte efectivo, incluida la orientación EXIF, el umbral, la inversión y la opción de recorte. La relación de aspecto y las dimensiones físicas de V-Carve siguen esa geometría.
- Convertir la vista de trayectorias en una escena XYZ proyectada en 3D, con órbita mediante arrastre, desplazamiento con Mayús/botón derecho, zoom con rueda y restablecimiento con doble clic.
- Mantener la sincronización de la trayectoria activa con el cursor NC y las coordenadas XYZ.
- Inicializar el programa WebGL incluso cuando el contexto ya se adquirió durante la detección de capacidades.
- Liberar VAO y buffers de las mallas sustituidas y limpiar las asignaciones parciales si falla una reconstrucción.
- Invalidar resultados de simulación de material cuando cambia o se sustituye el texto NC.

## Pruebas añadidas

- Geometría efectiva con márgenes, inversión y recorte desactivado; dimensiones reales del PNG de vista previa.
- Comprobaciones de regresión frontend para el arranque WebGL, liberación de recursos y controles de cámara.
- La suite existente de motores, NC Studio, API, cuentas, autenticación, permisos y aula se ejecuta en GitHub Actions antes de integrar.

## Siguientes hitos de producto

1. Validación visual real en Chrome/Edge con NC pequeños y largos, imágenes con EXIF/alfa y recálculos repetidos.
2. Mejorar el control CNC: herramienta, estado modal, líneas activas, progreso, avisos y lectura didáctica de G-code.
3. Evolucionar el Aula hacia un itinerario didáctico: lecciones guiadas, prácticas interactivas, cuestionarios, rúbricas, progreso y portafolio de trabajos.
4. Consolidar proyectos: persistir imagen fuente y parámetros CAM junto al NC, historial/versiones y exportación reproducible.
5. Ampliar motores y simulación solo con pruebas geométricas de herramienta y límites claramente documentados.

## Límites de seguridad y precisión

- El simulador de retirada de material continúa siendo **2.5D por campo de alturas**: no representa socavados, colisiones con mordazas ni validación de seguridad de máquina.
- La vista de trayectoria XYZ es una proyección visual del subconjunto NC interpretado; no sustituye al control CNC ni a una verificación de máquina.
- Mantener intactos \`main\`, datos de usuarios, secretos y variables de entorno durante el desarrollo.
- No integrar ni desplegar producción hasta que las pruebas automatizadas y las comprobaciones en navegador estén superadas.
