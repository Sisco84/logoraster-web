# LogoRaster V8.4 · Aether

Aplicación CAM de grabado CNC con tres espacios de trabajo: **V-Carve**, **Z-Depth** y **NC Studio**. El simulador de herramienta y retirada está diseñado para herramientas tipo V. La salida G-code general está orientada a GRBL 1.1; se incluye una definición gráfica de bloque Fagor opcional y comentada.

## Ejecutar

```powershell
py -3 -m pip install -r requirements.txt
py -3 LogoRaster_V8.py
```

En Windows también puedes iniciar la aplicación con `INICIAR_LOGORASTER.bat` después de instalar una vez las dependencias.

Para abrir una imagen desde consola:

```powershell
py -3 LogoRaster_V8.py logo.png salida.nc
```

## Renderizador 3D acelerado (opcional)

```powershell
py -3 -m pip install -r requirements_gpu.txt
```

LogoRaster utiliza OpenGL cuando las dependencias y el controlador están disponibles. Si no puede inicializarse, utiliza el renderizador CPU. La resolución de visualización puede reducirse durante la reproducción; no reduce la resolución CAM usada para calcular la retirada.

## Espacios de trabajo

### V-Carve

- Convierte una imagen en trayectorias de grabado con fresa V.
- La profundidad adaptativa se limita según el espacio disponible dentro del dibujo y la geometría real de la herramienta.
- Las filas vacías se omiten; cada isla activa se mecaniza como tramo independiente.
- Los huecos blancos entre islas se atraviesan a altura de desplazamiento con G0, no mediante un G1 de corte.
- Se conservan el orden raster de filas y la optimización de extremos dentro de cada fila.

### Z-Depth

- Interpreta la escala de grises como mapa de profundidad, dentro de los límites geométricos de herramienta y configuración.
- La simulación y el G-code comparten el mapa calculado por el motor Z-Depth.

### Simulador de mecanizado

- La herramienta V se reconstruye desde los metadatos del NC: ángulo, diámetro, punta, longitud útil, longitud total y mango cuando estén declarados.
- Diferencia movimientos rápidos G0, movimientos G1 y transiciones Z; presenta coordenadas, profundidad y volumen retirado estimado.
- El modelo de retirada es **2.5D por campo de alturas**. No representa sólidos con socavados ni comprueba colisiones con mordazas, fijaciones o portaherramientas.
- Rueda para zoom, arrastrar para orbitar/desplazar y doble clic para restablecer la cámara (según visor).

### NC Studio

NC Studio combina un editor de código NC a la izquierda y el simulador real de LogoRaster a la derecha.

**Editor**
- Numeración de líneas, colores para G, M, XYZ, parámetros y comentarios.
- Abrir y guardar `.nc`, `.gcode`, `.tap`, `.ngc` y `.cnc`.
- Deshacer/rehacer, buscar y reemplazar, sugerencias de comandos y numeración original conservada.
- Lectura y análisis del archivo en segundo plano; el resultado antiguo se descarta al abrir una versión más reciente.

**Simulación sincronizada**
- Seleccionar una línea permite localizar el movimiento correspondiente; durante la reproducción se resalta la línea NC activa.
- **Seguir simulación** mantiene visible la línea durante el movimiento. Al pausar, el editor queda libre para desplazamiento manual; se puede desactivar el seguimiento.
- La trayectoria UGS y el material retirado 3D son dos vistas del mismo programa NC.

**Herramientas didácticas**
- **Inspector CNC:** explica la instrucción seleccionada y muestra el estado modal por línea: unidades, coordenadas, plano, movimiento, avance, husillo, refrigerante, origen de trabajo y herramienta.
- Los modos que el NC no declara se marcan como supuestos provisionales del análisis; no se confunden con órdenes presentes en el archivo.
- **Avisos y errores:** señala movimientos rápidos por debajo de Z0, falta de modos básicos, G1 sin avance, husillo no declarado/parado, y códigos o ciclos no interpretados. Doble clic para saltar a la línea.
- **Estadísticas:** cuenta G0/G1/G2/G3, mide distancias de rápido y avance, profundidad máxima detectada y tiempo lineal orientativo.
- **Bloque:** permite editar X, Y, espesor Z y centro XY del material bruto.
- **V-Bit:** permite consultar metadatos y, de forma explícita, sustituirlos por una geometría manual para la sesión.

**Atajos**

| Atajo | Acción |
|---|---|
| `Ctrl+O` | Abrir NC en NC Studio |
| `Ctrl+S` | Guardar NC |
| `Ctrl+Shift+S` | Guardar como |
| `Ctrl+Enter` | Validar |
| `Ctrl+F` / `Ctrl+H` | Buscar / reemplazar |
| `Ctrl+Espacio` | Sugerencias de comandos |

## Definición del bloque bruto en Fagor

Los NC generados incorporan una línea como comentario portable:

```gcode
G21
(#DGWZ RECT [-125.000,125.000,-125.000,125.000,-15.000,0.000])
```

En un control Fagor compatible que admita `#DGWZ RECT`, elimina los paréntesis para activar la definición gráfica del bloque. En GRBL y otros controles se deja comentada. La Z inferior se calcula como 10 mm más profunda que la profundidad máxima generada; verifica que coincide con el bruto real.

## Estructura principal

| Archivo | Contenido |
|---|---|
| `LogoRaster_V8.py` | Aplicación e interfaz principal |
| `lr_engine.py` | Motor V-Carve y generación G-code |
| `zdepth_v6.py` | Motor Z-Depth |
| `lr_compute.py` | Previsualizaciones y mapas de cálculo |
| `gcode_simulator.py` | Parser NC, simulación de trayectoria y retirada |
| `nc_studio.py` | Editor, UI didáctica y sincronización |
| `nc_analysis.py` | Explicación por línea, estados modales, estadísticas y diagnósticos |
| `vbit_tool_model.py` | Geometría paramétrica de la fresa V |
| `gpu_stock_renderer.py` | Renderizador OpenGL opcional |
| `tests/` | Pruebas unitarias y de integración |

## Verificación

En un entorno con pantalla virtual:

```bash
xvfb-run -a pytest -q
```

La validación educativa no certifica que un programa sea seguro para mecanizar. Arcos, ciclos, macros, subprogramas, offsets y transformaciones no soportadas se avisan, pero no se simulan completamente. Comprueba siempre herramienta, bruto, origen, alturas y fijaciones; realiza una prueba en el aire antes de ejecutar el NC en la máquina.

## Herramientas
`py -3 tools/bench_planner.py [imagenes...]` compara el planificador por filas (V8.4) con el de islas (V8.6).
