# LogoRaster Web · Aether Pro: integración completa de propuestas Claude

Fecha: 5 de diciembre de 2026. Rama: `feat/aether-full-claude-proposals-20261205`.

## Entrega

Esta iteración completa la siguiente capa del informe de auditoría de Claude y conserva los arreglos de PR #41. La UI nueva vive principalmente en `web/ui-aether.js` y `web/ui-aether.css`, cargados después de `app.js`, para evitar reescribir los controladores y los IDs de la aplicación.

### NC Studio

- Selector de espacio de trabajo `Código / Simulación / Dividido`, con preferencia persistida por tipo de pantalla.
- Divisor accesible por ratón, táctil y teclado para cambiar la proporción del editor y simulador en escritorio.
- Modo Enfoque y adaptación vertical en móvil/tablet: simulación primero, editor a demanda.
- Agrupación de acciones por Archivo, Análisis, Aprender y Simulación sin sustituir sus controles ni escuchadores existentes.
- Transporte con botones uniformes Reproducir, Anterior, Siguiente y Reiniciar; en móvil añade Reproducir/Pausar, avance de bloque y selector de velocidad conectado al control NC.
- Lectura dinámica XYZ/F/S, tiempo transcurrido, restante y total estimado en la cabecera de simulación, además de marcas de rápidos/cortes en la línea de tiempo. El tiempo total se mantiene visible también en la vista de material retirado.
- Cámara de material 3D con órbita, paneo y zoom mediante ratón o táctil; alternativa Canvas 2D interactiva cuando WebGL2 no está disponible. Los tamaños X/Y/Z del bloque se editan desde la vista de material retirado.
- Inspector extendido con Estadísticas, Tiempos y preflight unificado: interpreta el resultado del parser, las alertas del análisis CNC, los metadatos de herramienta y las cotas reales de corte. El contador de avisos abre el panel de diagnósticos mediante ratón o teclado.
- Marcas en el margen del editor para rápidos, cortes y entradas Z; resaltados independientes para caret, rango de selección y bloque ejecutado, además del seguimiento sincronizado.

### V-Carve y Z-Depth

- Flujo guiado Imagen / Ajustes / Resultado. En móvil, Ajustes se abre como panel inferior; la imagen de trabajo queda despejada.
- El selector de vista V-Carve se desplaza fuera del escenario para evitar que tape la pieza.
- Tarjetas de desglose por Corte, Entradas Z, Rápidos, Pausas y Otros, con barras proporcionales y sugerencias prácticas según la distribución temporal, sin recomendar avances inseguros.
- La estrategia V-Carve añade **Contorneado por línea central** al selector. Es una nueva opción real del motor: adelgazamiento Zhang–Suen, trazado de segmentos y generación G-code con la profundidad local V-bit ya calculada y limitada por la geometría/distancia de seguridad existente.
- La estrategia por islas sigue siendo la predeterminada; la estrategia por filas se conserva. El cambio no altera la profundidad máxima solicitada ni introduce un límite extra por tipo de herramienta.

### Aula y sistema visual

- Tema claro Aula alternable con el tema oscuro, recordado localmente.
- Navegación móvil inferior V-Carve / Z-Depth / NC Studio / Aula y barra de acciones fija contextual.
- Menú de cuenta compacto en dispositivos estrechos.
- Diagramas SVG didácticos para planos G17–G19, sentidos G2/G3 y ciclos G81/G83.
- Diagrama esquemático de geometría en la ficha de herramienta.
- Botón para insertar la lección abierta en NC Studio y probarla en la simulación.
- Iconografía SVG unificada en navegación y transporte NC; controles táctiles, switches más visibles, contraste reforzado, foco de teclado, áreas seguras y respeto por `prefers-reduced-motion`.

## Desglose temporal

`engine/nc_time.py` calcula tiempo teórico por movimiento interpretado. Los rápidos usan aproximación de eje dominante a 5000 mm/min; los movimientos alimentados usan la distancia 3D y el avance modal cuando está disponible; los movimientos verticales puros se clasifican como entradas y G4 se añade como pausa. Se informa explícitamente que no se modelan aceleraciones, jerk, look-ahead del control, overrides, rampa de husillo ni retardos propios de la máquina. No equivale al tiempo exacto observado en una CNC.

## Compatibilidad y seguridad

- Se preservan los IDs estáticos del HTML; el inventario generado está en `docs/ui-contract.md`.
- El código nuevo está aislado, no cambia el modelo existente de interpretación NC, ni el parser de movimientos, ni los metadatos de herramienta.
- Las estrategias de islas y filas permanecen sin cambios y siguen siendo seleccionables.
- Centroline es una trayectoria geométrica de eje medio para V-Carve; antes de mecanizar debe verificarse el resultado en el simulador, especialmente en logos con bifurcaciones, puntos aislados, trazos muy gruesos o conexiones estrechas.
- Las estimaciones temporales son comparativas y teóricas; revisar avances, límites de máquina, herramienta, fijación, cero pieza y altura segura antes de ejecutar.

## Verificación

La suite CI incluye compilación Python, regresiones previas, pruebas de esqueletización/centroline, cálculo temporal, contrato de IDs y comprobaciones estáticas del nuevo shell adaptativo; también se comprueba la sintaxis de `web/ui-aether.js`. Las pruebas de navegador automatizadas de Playwright del informe original no sustituyen una comprobación visual en equipos físicos.


## Ajustes NC Studio · bloque 3D y transporte

- Los cuatro botones del transporte tienen dimensiones iguales.
- El cubo y los botones redundantes de vistas Planta/Frente/Lateral/Isométrica se han retirado del visor sincronizado; el tiempo estimado total, transcurrido y restante ocupa esa zona.
- Los campos X/Y/Z del bloque simulado quedan visibles junto a las vistas. Son parámetros de la representación del material, no modifican el programa G-code.
- El visor de material retirado conserva órbita (arrastre izquierdo), paneo (botón derecho/Mayús), zoom (rueda y controles en pantalla), y gesto de dos dedos en táctil.
- Si WebGL2 no está disponible, se genera un modelo 3D simplificado en Canvas 2D con los mismos gestos de cámara; solo se usa el PNG estático si no se puede inicializar ninguno de los dos renderizadores.
