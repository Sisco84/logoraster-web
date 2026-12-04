# LogoRaster Web 3.0 · Estado de desarrollo

Rama de desarrollo: `v3.0-dev`
Producción: `main` (V2.0) — no se modifica ni se despliega desde esta rama.

## Primera entrega técnica completada

- [x] Hoja de ruta 3.0 y flujo de integración continua.
- [x] Z-Depth web con selección de herramienta V-bit, cilíndrica plana y esférica.
- [x] Metadatos de herramienta en G-code para identificar correctamente la herramienta utilizada.
- [x] Simulación de retirada de material con geometría de V-bit, plana y esférica.
- [x] Vista WebGL2 y representación alternativa CPU con herramientas visibles.
- [x] Persistencia de proyecto ampliada: imagen original, parámetros CAM serializados y G-code.
- [x] Actualización de proyectos existentes sin pérdida de campos antiguos.
- [x] Migración aditiva de base de datos para columnas de proyectos.
- [x] Validación de tipo, firma, integridad, tamaño y dimensiones de imágenes subidas.
- [x] Guardar y abrir el proyecto completo desde el panel de Aula.
- [x] Actualización de un proyecto existente sin crear duplicados al volver a guardarlo.
- [x] Prueba de ida y vuelta de imagen fuente y parámetros del proyecto.
- [x] Evitar que abrir un NC nuevo sobrescriba accidentalmente el proyecto anterior.

## Validación automatizada

Última ejecución verificada:
- Commit: `039efe3236805b2b79aa0d4966645995562f2ed2`
- GitHub Actions: **success**
- Python: compilación correcta.
- Pytest: **61 passed, 15 skipped**.
- JavaScript: `node --check` correcto para `app.js`, `account.js` y `stock3d.js`.

Los 15 tests omitidos corresponden a pruebas que requieren pantalla, hardware o condiciones especiales del entorno. No se contabilizan como pruebas superadas.

## Límites conocidos que siguen pendientes

- La retirada de material web continúa usando un campo de alturas 2.5D. No es una simulación volumétrica completa y no certifica colisiones con mordazas, fijaciones, husillo o máquina.
- Los ejercicios y entregas del Aula siguen centrados en texto NC; falta hacer que transporten un proyecto CAM completo con su imagen y parámetros.
- Faltan pruebas visuales en navegadores reales y una ronda de pruebas funcionales con el usuario.
- Falta diseñar almacenamiento duradero de archivos, copias de seguridad y restauración probada antes de un uso institucional.
- La base PostgreSQL gratuita actual tiene fecha de caducidad; se debe resolver antes de que venza y antes de considerar producción estable.

## Próxima prioridad

1. Probar en navegador real el guardado y la restauración completa de proyectos V-Carve y Z-Depth.
2. Asociar proyectos CAM completos a actividades y entregas del Aula, conservando versiones y retroalimentación docente.
3. Completar la simulación NC: herramienta, reproducción, cámara, precisión y avisos explícitos de límites.
4. Rediseñar la experiencia de taller sin eliminar controles avanzados.
5. Validar persistencia, backups, seguridad y rendimiento en el alojamiento previsto.
