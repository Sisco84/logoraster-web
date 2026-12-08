# LogoRaster Web 3.1 · Estado de desarrollo

Última revisión: 8 de diciembre de 2026.

## Estado de integración

- main es la rama de producción y Render despliega automáticamente desde ella.
- Las mejoras se integran mediante Pull Request y GitHub Actions; no se anuncia una versión como publicada hasta que Render confirma el estado live.
- El estado histórico de la rama v3.0-dev no sustituye la inspección de main.
- PRs recientes integradas: #106 contraste de interruptores en modo claro; #107 lotes adaptativos del barrido de material; #108 compresión incremental de checkpoints; #109 recorte V-Carve con menos memoria; #110 limpieza de imagen fuente en proyectos NC-only.
- Las PR #106–#110 completaron CI con éxito. Comprobar el último deploy de Render antes de comunicar el estado de producción.

## Funcionalidades completadas en main

- V-Carve con compensación geométrica V-bit y previsualización alineada con el área mecanizable.
- Z-Depth con herramientas V-bit, plana y esférica; trayectorias optimizadas y metadatos NC.
- NC Studio: análisis modal de G-code, reproducción sincronizada, velocidades ajustables, trayectoria 2D/3D y simulación de retirada de material 2.5D.
- Simulación de material con control de herramienta, dimensiones del bruto, resolución, cámara navegable y reproducción a partir de checkpoints.
- Biblioteca local de herramientas y perfiles de corte por material; su aplicación a CAM es explícita y no reescribe el NC automáticamente.
- Proyectos con snapshot versionado, parámetros, origen, G-code e imagen fuente opcional; restauración y aislamiento por propietario.
- Aula con cuentas, roles, clases, actividades, entregas NC y feedback.
- Mejoras de rendimiento en buffers WebGL, memoria de barridos y codificación de checkpoints; cancelación de cálculos obsoletos.
- Controles de modo claro reforzados, incluidos los toggles de Mantener proporción y Recortar márgenes.

## Límites actuales

- La simulación de material es 2.5D por campo de alturas. No representa socavados y no detecta colisiones con mordazas, fijaciones, husillo o máquina.
- La biblioteca de herramientas se guarda en el navegador; todavía no se sincroniza entre dispositivos ni cuentas.
- El proyecto CAM se guarda y restaura, pero las actividades/entregas del Aula siguen centradas en texto NC; no conservan todavía el proyecto CAM completo como versión entregada.
- El esquema de base de datos usa migraciones aditivas propias; falta incorporar Alembic de forma completa.
- No están terminados autosalvado recuperable, resolución de conflictos, verificación de correo y recuperación de cuenta.
- Faltan una estrategia de backups/restauración probada y una solución de almacenamiento externo duradero para archivos a mayor escala.
- Hay que realizar pruebas funcionales visuales en navegadores reales, especialmente en móvil/tablet y con cargas grandes.

## Próximas prioridades verificadas

1. Finalizar la ronda de pruebas funcionales de interfaz, incluidos los dos interruptores del modo claro.
2. Consolidar el gestor Ribbon y el panel contextual de herramientas sin retirar controles avanzados.
3. Mejorar la fluidez de WebGL y la carga/reproducción de checkpoints en equipos modestos.
4. Vincular proyectos CAM completos a actividades y entregas del Aula.
5. Sincronizar la biblioteca de herramientas por cuenta y dispositivo.
6. Añadir autosalvado y recuperación de proyectos con control de conflictos.
7. Introducir Alembic y ensayar backup/restore de PostgreSQL; preparar almacenamiento externo para imágenes.
8. Completar recuperación de cuenta y verificación de correo antes de despliegue institucional.

## Seguridad de máquina

El G-code debe validarse en el control real y probarse en vacío. La simulación 2.5D no certifica seguridad ni comprueba colisiones reales.
