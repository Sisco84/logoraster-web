# LogoRaster V8 · Aether

## V8.7.7 · profundidad real y presupuesto global del barrido local

- Los carriles locales mantienen una profundidad constante por trazado: el mínimo seguro de sus puntos. Así, la huella simulada no supone que la fresa corta a una profundidad creciente durante el desplazamiento XY cuando el emisor realiza el descenso vertical al final del tramo.
- El paso entre carriles se adapta a la profundidad segura mínima de cada componente residual, no solo a la profundidad máxima solicitada. Esto reduce la separación en restos cercanos al borde, especialmente con fresas de ángulo amplio.
- Cuando el diámetro efectivo es menor que el paso de la cuadrícula, se generan carriles subpíxel entre filas/columnas. El desplazamiento respecto a la celda muestreada se resta de la holgura geométrica. Cada carril recto se emite con dos extremos y profundidad constante, reduciendo puntos NC sin alterar su segmento físico.
- El presupuesto de barrido se aplica al cálculo completo, sumando las rondas: máximo 8.000 trazados y 75.000 puntos entre las tres pasadas locales.
- La API, el área CAM y los comentarios NC muestran también el total de puntos usados.
- Añadidas regresiones para la profundidad constante por carril y el agotamiento progresivo del presupuesto global.

## V8.7.6 · barrido local para bolsillos residuales amplios

- Además de las pasadas por eje central, el contorneado puede añadir carriles locales sobre componentes residuales amplios y conectados, cubriendo bolsillos interiores que no se resuelven bien con un único esqueleto.
- Los carriles siguen celdas residuales contiguas y limitan su profundidad con el mapa de holgura de la máscara original; las celdas fuera del dibujo nunca se usan.
- Cada nueva pasada se valida con la misma envolvente física de la V-bit y solo se conserva cuando reduce estrictamente las celdas residuales.
- El barrido alterna la fase de los carriles entre rondas, tiene límites duros de 8.000 trazados y 75.000 puntos y detiene la generación cuando alcanza esos presupuestos. Si se alcanza un límite, el motor lo devuelve como estado explícito y la interfaz advierte que quedan zonas por revisar.
- El mapa de holgura del material se reutiliza entre rondas para evitar recalcular la distancia euclídea.
- La interfaz y la cabecera NC muestran el número de rondas y trazados de barrido local, además de la limpieza por eje central.

## V8.7.5 · descartar pasadas de limpieza sin mejora

- Una ronda residual solo se acepta si la simulación geométrica de cobertura reduce estrictamente las celdas objetivo que permanecen sin cubrir.
- Si la nueva trayectoria no mejora la cobertura, se descarta antes de generar el NC; no se añaden movimientos que no aportan retirada detectable de material.
- El NC y la interfaz muestran «estancada: sin mejora adicional» cuando el bucle se detiene por falta de progreso.
- Añadida una regresión que fuerza una ronda sin mejora y verifica que sus coordenadas no aparecen en el G-code final.

## V8.7.4 · profundidad efectiva del corte residual

- El clasificador tiene en cuenta la profundidad geométrica efectiva calculada para la operación, además del ángulo y diámetro de punta.
- Si la profundidad efectiva es inferior al mínimo de 0,03 mm que admite el generador de trayectorias de limpieza, todos los componentes residuales quedan como «sin eje seguro» para los parámetros actuales; no se muestran como candidatos de pasada automática.
- Añadida regresión para comparar la misma geometría con profundidad efectiva de 0,02 mm y 0,5 mm.

## V8.7.3 · clasificación de restos con la herramienta actual

- Los componentes residuales conectados se clasifican según exista o no un eje central continuo de al menos dos celdas con holgura suficiente para alcanzar la profundidad mínima de corte de 0,03 mm.
- La capa roja identifica componentes con una pasada adicional segura detectable; la capa ámbar identifica componentes sin un eje seguro con la V-bit y los parámetros actuales.
- La respuesta CAM muestra los recuentos de celdas y componentes de ambas clases. La leyenda explica que el ámbar requiere revisar herramienta, profundidad o geometría.
- El clasificador reutiliza un único búfer de distancias para reducir el pico de memoria en máscaras CAM de alta resolución; también valida la compatibilidad dimensional de las máscaras.
- La clasificación es conservadora y por componente conectado: no garantiza que cada celda marcada en rojo se elimine por completo ni sustituye una prueba física.

## V8.7.2 · limpieza residual adaptativa

- El número máximo de rondas de limpieza del contorneado central se adapta al ancho máximo de las zonas objetivo y al radio físico de corte de la V-bit.
- Las puntas estrechas reciben más rondas potenciales; las herramientas de mayor ángulo y alcance no repiten pasadas innecesarias.
- Se mantiene un límite duro de ocho rondas y se detiene antes cuando la estimación de material residual deja de disminuir.
- La cabecera NC y la respuesta CAM exponen rondas ejecutadas, máximo calculado y celdas residuales estimadas.
- La interfaz muestra el presupuesto de limpieza aplicado junto al número de trazados y el residuo estimado.
- Añadida capa roja transparente y opcional «Restos estimados» en la vista de diseño. Se genera a partir de la máscara residual final del motor, se alinea con la previsualización CAM y se puede ocultar independientemente de la trayectoria NC. La capa es una estimación raster y no una simulación volumétrica del material.

## V8.7.1 · cobertura física y limpieza residual de línea central

- La detección de material pendiente ya no ajusta cada punto de corte al centro de una celda CAM: conserva las coordenadas XY físicas de la pasada y usa un índice espacial de muestras de la V-bit.
- Una celda solo se considera retirada cuando la envolvente de la herramienta cubre su rectángulo completo, no únicamente su centro. Se incluye un margen conservador por el muestreo entre puntos.
- La limpieza residual puede repetir hasta tres rondas, volviendo a calcular la cobertura después de cada una para encontrar bolsillos que permanecían ocultos.
- Se conservan componentes residuales pequeños de dos celdas que antes se descartaban como ruido.
- La limpieza sigue limitando la profundidad y la huella de la fresa a la máscara original del dibujo.
- Añadidas regresiones para la cuantización subcelda, la cobertura completa de celda y pequeños restos desconectados.

## V8.1.0 — Simulador de mecanizado

### Simulación 3D y geometría V-bit
- El simulador de retirada queda limitado explícitamente a herramientas tipo V, como se solicita para esta etapa.
- Una única definición geométrica (`vbit_tool_model.py`) alimenta el cálculo de retirada y la representación de la herramienta.
- Modelo V-bit generado a partir de diámetro, ángulo incluido, diámetro de punta y longitud de corte; mango y longitud total solo se representan cuando sus metadatos están disponibles.
- Malla OpenGL de la herramienta suavizada a 96 segmentos radiales y reutilizada entre fotogramas.
- La herramienta y la superficie usan un sistema de coordenadas canónico común. Se reconocen programas con profundidad positiva o negativa, con idéntica superficie de retirada para programas equivalentes.
- HUD en vivo: profundidad alcanzada, coordenadas XYZ, clase de movimiento (rápido, corte o avance/transición), volumen estimado retirado y resolución de la malla.
- Cálculo de volumen retirado a partir del mapa de alturas.

### Fluidez y reproducción
- La física de retirada conserva la resolución CAM completa; solo se reduce la malla de visualización.
- Render CPU optimizado: elimina la ordenación de cientos de miles de polígonos Python y usa ordenación NumPy; malla adaptativa más ligera durante la reproducción.
- Render GPU: caché de coordenadas XY, malla de herramienta reutilizada y evita una reconstrucción duplicada al cambiar el modo de reproducción.
- Instantáneas de reproducción con publicación más frecuente y actualización de HUD sincronizada con el reloj de G-code.
- Corregido el doble clic necesario para iniciar: un callback tardío de `Tk.Scale` podía cancelar el reinicio automático; ahora se ignoran los callbacks que notifican el fotograma que ya está seleccionado.
- Doble clic en el visor para restablecer la cámara, tanto en el render CPU como en el OpenGL.

### Pruebas
- Pruebas de Z positivo y negativo, clasificación de corte/retirada, equivalencia de superficies, volumen, fidelidad entre solver y reproducción, geometría V-bit y render CPU.
- Prueba de integración Tkinter: un solo clic calcula y pone en marcha la simulación automáticamente.

### Alcance y límites conocidos
- El material se simula como un **campo de alturas 2.5D**: representa la superficie superior y el volumen retirado estimado. No es un sólido 3D general y no modela socavados, cavidades cerradas ni colisiones con mordazas o utillaje.
- La geometría de la herramienta es fiel a los parámetros y metadatos disponibles; no inventa la longitud del mango ni del portaherramientas si esos datos faltan.
- El render OpenGL requiere `requirements_gpu.txt`. Sin esas dependencias, el programa utiliza el renderizador CPU optimizado.

## V8.0.0 — Base Aether
- Rediseño de interfaz, pre-vuelo, motor separado de la UI y cambios de generación G-code descritos en la versión anterior.

## V8.2.0 · NC Studio

- Añadido **NC Studio** como tercer espacio de trabajo, junto a V-Carve y Z-Depth.
- Editor NC integrado en la ventana principal con numeración de líneas, colores de sintaxis para G/M, ejes, parámetros y comentarios, selección de línea, deshacer/rehacer y desplazamiento horizontal/vertical.
- Apertura y guardado de `.nc`, `.gcode`, `.tap`, `.ngc` y `.cnc`.
- Validación de interpretación del programa y avisos explícitos para movimientos/códigos que el simulador no representa completamente.
- Simulador LogoRaster incrustado a la derecha: conserva las vistas UGS y material 3D, con cálculo de material asíncrono.
- Sincronización bidireccional: cursor de código → movimiento de trayectoria; reproducción → línea NC resaltada.
- La simulación 3D se actualiza automáticamente tras una pausa breve de edición. La resolución/quality sigue siendo seleccionable.
- Cambios internos en `GCodeSimulationWindow` para permitir modo embebido y reemplazar programas desde texto sin reconstruir la interfaz.
- Atajos contextuales Ctrl+O / Ctrl+S y Ctrl+Enter para validar el programa en NC Studio.
- Búsqueda y reemplazo (Ctrl+F / Ctrl+H), con resaltado de coincidencias.
- Sugerencias de comandos CNC (Ctrl+Espacio), insertadas en la posición del cursor.
- El diálogo de búsqueda se amplía correctamente si se solicita reemplazo mientras ya está abierto.
- La simulación de trayectorias UGS existente se mantiene sin rediseño.

### Alcance del intérprete

El visor conserva el alcance documentado del parser: movimientos lineales G0/G1, unidades G20/G21, posicionamiento G90/G91 y feed modal. Los arcos G2/G3 se notifican y no se dibujan como arco exacto; ciclos, macros, offsets desconocidos y transformaciones no soportadas siguen requiriendo revisión. NC Studio no certifica que un programa sea seguro para máquina.


## V8.3.0 · Correcciones de rendimiento, bloque bruto y V-Carve

### NC Studio: carga y simulación de material
- Interpretación de NC en segundo plano para evitar bloquear la interfaz al abrir o editar programas grandes.
- Los resultados de parsers antiguos se descartan; solo la última versión del editor puede sincronizarse con el simulador.
- Corregida la llamada de previsualización 3D rápida para admitir `quality_override="Rápida"`.
- La cabecera `(Area: XxY mm, centro X... Y...)` de LogoRaster proporciona dimensiones y centro XY del bloque bruto.
- Programas sin metadatos infieren un bruto compacto a partir de movimientos G1 de corte; se ignoran G0 de home y posicionamiento.
- Añadida configuración de dimensiones X/Y, centro XY y espesor Z del bloque. Z0 corresponde a la cara superior.
- El kernel de retirada limita el corte al espesor físico configurado y genera un aviso si el NC sobrepasa la cara inferior.
- El cálculo asíncrono captura una copia inmutable de los movimientos, herramienta y bloque para evitar mezclar documentos cuando el usuario abre otro archivo.

### V-Carve: restauración del orden de mecanizado
- Revertido el reordenamiento global de filas por proximidad, que podía aumentar los rápidos en logotipos dispersos.
- Restaurado el barrido raster secuencial de filas activas.
- Se mantiene la optimización por extremo más cercano para islas dentro de cada fila, ahora con índice espacial y coordenadas de centro de celda en modo adaptativo.
- Cada isla mantiene su propio movimiento de entrada; los huecos blancos se atraviesan con G0 a Z de desplazamiento, nunca con un G1 de corte.

### Pruebas añadidas
- Detección de metadatos `Area` y `STOCK_THICKNESS`.
- Exclusión de rápidos de home en la estimación del bloque.
- Bloque configurado y centrado con dimensiones físicas verificables.
- Recorte de retirada en el espesor del bruto.
- Prueba raster con islas separadas: ningún G1 corta por celdas blancas y las filas conservan el barrido establecido.
- Prueba de escalabilidad con miles de islas pequeñas.
- Prueba Tk de NC Studio que abre un programa, crea el bloque bruto definido por metadatos y comprueba la retirada 3D.
- Resultado actual: 26 pruebas superadas bajo Xvfb.

## V8.6.0 · trayectorias por islas, marco rectangular y simulación fluida
### Trayectorias V-Carve (prioridad P0)
- Nuevo planificador **por islas**: cada isla se mecaniza completa en zigzag, enlazando filas contiguas
  sin levantar la herramienta; solo entre islas se sube a Z de desplazamiento y se salta con G0 a la isla más cercana.
  Banco de pruebas (`tools/bench_planner.py`, imágenes sintéticas): tiempo teórico −35 % a −72 %,
  distancia en G0 −87 % a −92 %, pasadas con herramienta abajo −43 % a −54 %.
- El planificador por filas de la V8.4 sigue disponible (selector ISLAS / FILAS) y produce **exactamente** el mismo
  cuerpo de G-code que la V8.4.1 (prueba dorada).
- Prueba nueva de cobertura: todo G1 queda dentro de la máscara, ningún centro de celda pasa del mapa seguro y
  cada celda activa alcanza su profundidad (ambos planificadores).
### Mapa de trabajo
- `WorkFrame`: marco único (ancho, alto, celdas, origen) compartido por previsualización, motor, bruto y cabeceras.
- **Anchura X y Altura Y** independientes, con «Vincular proporciones» (altura según la imagen efectiva, tras umbral,
  inversión y recorte). «Recortar al dibujo» pasa a ser una opción real (antes `crop` se ignoraba).
- **Selector de origen 3×3** (9 posiciones). Cabeceras `(Area…)`, `(Origen…)`, metadatos de bruto y `#DGWZ` coherentes.
- Z-Depth también es rectangular y admite los 9 orígenes. Las bandas de relleno nunca se mecanizan (tampoco invertido).
- Los proyectos anteriores a V8.6 se abren como lienzo cuadrado sin vincular, para no cambiar su geometría.
### NC Studio
- Tres estados separados: **cursor** (edición), **línea seleccionada** (clic o teclas de navegación) y **línea en
  reproducción**. Escribir ya no mueve el simulador ni el Inspector.
- Recargar el programa tras editar conserva la posición de la simulación (antes volvía a la línea 1).
- Inspector CNC **opcional y bajo demanda**: oculto no se ejecuta el análisis didáctico; con caché por versión del texto.
  «Mostrar el bloque en ejecución» es opt-in.
- El material 3D **ya no se calcula al abrir ni al editar**: solo al abrir la pestaña 3D. Pestaña inicial: Trayectorias · UGS.
- «Simular» (barra inferior, carril y diálogo de generación) abre el G-code en NC Studio integrado.
### Simulación fluida
- Render 3D del material: 175–320 ms → ~30 ms por fotograma (z-buffer vectorizado; sombreado de la fresa en bloque).
- Se corrige el orden de las caras laterales del bloque (las traseras tapaban a las delanteras).
- Trayectoria 2D/3D: 130–175 ms → 35–47 ms con 14 000 movimientos (una imagen RGBA con caché de cámara en lugar de
  hasta 16 000 `create_line`).
### Pruebas
- 61 pruebas (Xvfb): marco, planificadores, orígenes, Z-Depth rectangular, interfaz, NC Studio y rendimiento.

## V8.4.1 · «Invertir» desactivado por defecto
- «Invertir blanco y negro» se apaga al importar cada imagen y no se restaura al reabrir el programa
  (antes se guardaba con los ajustes de sesión y el valor podía quedar activo sin que se notara).
- V-Carve y Z-Depth tienen cada uno su propia casilla (antes compartían una sola variable).
  Los proyectos .lgr conservan la inversión que se guardó de forma explícita.
- Con «Invertir» activo, el lienzo muestra el distintivo «INVERTIDO · se mecanizan las zonas CLARAS»
  y el pre-vuelo emite un aviso.
- Pre-vuelo: aviso informativo cuando la zona a mecanizar llega a todo el borde de la imagen
  (señal típica de que se está grabando el fondo).
- Pruebas nuevas: tests/test_v841_invert.py (40 pruebas en total, Xvfb).
- Sin cambios en el motor ni en el G-code generado.

## V8.4.0 · NC Studio didáctico, bloque Fagor y metadatos CNC

### NC Studio: aprendizaje y validación
- Añadido `nc_analysis.py`, un analizador didáctico separado del parser geométrico. Explica cada bloque, conserva los estados modales por línea y muestra coordenadas destino, distancia del bloque y avance.
- Inspector CNC sincronizado con el cursor y con la línea activa durante la reproducción.
- Se muestran unidades, modo absoluto/incremental, plano, movimiento modal, modo de avance, F, S, husillo, refrigerante, origen de trabajo y número de herramienta.
- Los valores no declarados en el NC aparecen marcados como supuestos provisionales; no se presentan los valores por defecto del simulador como órdenes reales del programa.
- Nueva pestaña de avisos y errores con doble clic para saltar a la línea afectada, y pestaña de estadísticas con recuento G0/G1/G2/G3, distancias, profundidad y tiempo lineal orientativo.
- La validación diferencia peligros potenciales, avisos y límites de interpretación. Arcos G2/G3, ciclos fijos, subprogramas, offsets y funciones dependientes del control se advierten; no se simulan como movimientos lineales ficticios.
- La línea ejecutada permanece visible mediante seguimiento automático durante la reproducción. El seguimiento puede desactivarse desde el editor y queda quieto al pausar para permitir navegación manual.
- Lectura del archivo NC en hilo de trabajo, además de la interpretación asíncrona ya existente. Los resultados obsoletos se descartan si se solicita abrir un archivo más reciente.
- Añadidos diálogos de configuración del bloque bruto y de la geometría V-bit. Los metadatos LR_META del archivo prevalecen; una herramienta manual solo los sustituye cuando el usuario activa expresamente la opción de sesión.

### Cabecera NC y Fagor
- Se leen líneas `#DGWZ RECT [...]` tanto activas como comentadas y se convierten en dimensiones, centro y espesor del bloque bruto de NC Studio.
- La generación LogoRaster añade la definición `(#DGWZ RECT [...])` como comentario portable, con coordenadas calculadas a partir del tamaño de pieza, centro XY y profundidad máxima real más 10 mm de margen en Z.
- La línea va precedida por G21. Para controles Fagor compatibles puede activarse eliminando los paréntesis. En GRBL y otros controles se mantiene comentada y se ignora.
- La reconstrucción de herramienta V-bit da prioridad a `LR_META:TOOL_*`; se han añadido pruebas para comprobar que ángulo, diámetro, punta y longitud de corte no se sustituyen por valores iniciales de la interfaz.

### V-Carve: control de trayectorias vacías
- Se mantiene el barrido raster de filas no vacías y el orden de islas por extremo más cercano dentro de cada fila.
- Cada isla de píxeles activos genera su propio tramo de corte. Los intervalos blancos entre islas se recorren a Z de desplazamiento mediante G0; no se deben emitir tramos G1 de corte a través del fondo blanco.
- Se amplía la prueba geométrica para muestrear los segmentos G1 y verificar que permanecen dentro de las celdas activas, además de comprobar el orden de filas.
- Nota de compatibilidad: un archivo NC antiguo conserva las trayectorias con las que se generó. El programa de la captura facilitada anteriormente declaraba `LogoRaster V7.0.0-rc7`; para obtener el recorrido recortado de la versión actual hay que volver a generar el NC desde la imagen con V8.4.

### Verificación
- `xvfb-run -a pytest -q`: 35 pruebas superadas, incluidas pruebas de integración de la interfaz, lectura asíncrona, seguimiento de línea, prioridad de herramienta, geometría DGWZ, bloque bruto y trayectorias V-Carve.
- Captura de control de NC Studio generada con ventana Tk real bajo pantalla virtual; el material bruto y la retirada se muestran en la pestaña 3D.

### Límites conocidos
- El simulador de material continúa siendo un campo de alturas 2.5D, no un motor de sólidos 3D completo.
- Los arcos, ciclos fijos, macros, subprogramas, offsets complejos y transformaciones dependientes del control se informan, pero no se expanden ni certifican.
- `#DGWZ` no es una instrucción universal GRBL. Solo debe descomentarse en controles Fagor/modelos y configuraciones que admitan esa definición gráfica de bruto.
