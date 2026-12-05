/* Practical ISO learning path for NC Studio.
   Lessons load a complete example into the editor only after an explicit confirmation.
   Progress is stored locally in this browser; it is not synchronized to the classroom account. */
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? '').replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  })[char]);

  const lessons = [
    {
      id: 'program-structure',
      level: '01 · Inicial',
      title: 'Estructura y preparación ISO',
      objective: 'Reconocer el bloque de preparación y separar configuración modal, posicionamiento y final del programa.',
      concepts: [
        ['G21', 'Trabajar en milímetros.'],
        ['G17', 'Seleccionar el plano XY.'],
        ['G90', 'Programar coordenadas absolutas.'],
        ['G94', 'Expresar el avance en unidades por minuto.'],
        ['G0', 'Posicionar rápidamente; no usarlo como movimiento de corte.'],
        ['M5 / M30', 'Detener el husillo y finalizar el programa.']
      ],
      steps: [
        'Lee la primera línea de preparación y explica qué cambia cada código modal.',
        'Localiza el posicionamiento rápido de Z y XY.',
        'Comprueba que el programa termina con la parada y el fin de programa.'
      ],
      observe: [
        'El simulador debe mostrar los desplazamientos G0 como movimientos rápidos.',
        'Las unidades internas de la trayectoria se normalizan a milímetros.',
        'El bloque de preparación no genera por sí mismo una trayectoria de corte.'
      ],
      check: '¿Por qué G21 y G90 no son equivalentes?',
      answer: 'G21 selecciona milímetros; G90 selecciona coordenadas absolutas. Controlan estados modales distintos.',
      warning: 'Z10 es solo un valor didáctico. Una altura segura real depende de la pieza, las mordazas, la longitud de herramienta y el cero de trabajo.',
      program: `%
O1001 (ESTRUCTURA DE UN PROGRAMA 3 EJES)
G21 G17 G90 G94
G0 Z10
G0 X0 Y0
M5
M30
%`
    },
    {
      id: 'rectangle-absolute',
      level: '02 · Inicial',
      title: 'Contorno rectangular con G90',
      objective: 'Crear un contorno cerrado de 40 × 30 mm con movimientos lineales y coordenadas absolutas.',
      concepts: [
        ['G0', 'Aproximación rápida a una altura de seguridad previamente comprobada.'],
        ['G1', 'Movimiento lineal al avance F activo.'],
        ['X / Y', 'Coordenadas del plano de trabajo.'],
        ['Z', 'Altura o profundidad. En este ejemplo, Z negativa representa penetración.'],
        ['F', 'Avance programado; el valor de ejemplo no es una recomendación de mecanizado.']
      ],
      steps: [
        'Identifica el punto inicial X0 Y0.',
        'Sigue las cuatro aristas del rectángulo en orden.',
        'Comprueba que el último G1 vuelve al punto inicial.',
        'Verifica que la herramienta se retira antes de detener el husillo.'
      ],
      observe: [
        'El recorrido de corte forma un rectángulo cerrado de 40 × 30 mm.',
        'Los cuatro lados se ejecutan con G1.',
        'El movimiento final G0 Z10 es una retirada, no un corte.'
      ],
      check: 'Con G90 activo, ¿qué significa X40 Y30?',
      answer: 'El punto absoluto X40 Y30 respecto al origen de trabajo activo.',
      warning: 'S8000, F500 y Z-0.5 son valores ilustrativos. No los uses como parámetros recomendados para una herramienta, material o máquina real.',
      program: `%
O1002 (CONTORNO RECTANGULAR 40 X 30)
G21 G17 G90 G94
G0 Z5
G0 X0 Y0
S8000 M3
G1 Z-0.5 F150
G1 X40 Y0 F500
G1 X40 Y30
G1 X0 Y30
G1 X0 Y0
G0 Z10
M5
M30
%`
    },
    {
      id: 'incremental',
      level: '03 · Inicial',
      title: 'El mismo contorno con G91',
      objective: 'Repetir un rectángulo usando desplazamientos incrementales y regresar después al modo absoluto.',
      concepts: [
        ['G90', 'Las cotas se miden desde el origen activo.'],
        ['G91', 'Cada cota representa un desplazamiento desde la posición actual.'],
        ['G90 / G91', 'Son modales: el último modo seleccionado continúa activo hasta cambiarlo.']
      ],
      steps: [
        'Sitúate en X0 Y0 con G90.',
        'Activa G91 antes de los cuatro lados.',
        'Suma +20 en X, +10 en Y, -20 en X y -10 en Y.',
        'Restaura G90 al terminar.'
      ],
      observe: [
        'La trayectoria forma un rectángulo de 20 × 10 mm.',
        'El punto final coincide con el punto de partida.',
        'La línea G90 final restaura el modo absoluto para los siguientes bloques.'
      ],
      check: 'Con G91 activo, ¿qué hace X-20?',
      answer: 'Desplaza el eje X veinte milímetros en sentido negativo desde la posición actual.',
      warning: 'No olvides restaurar G90 si el siguiente bloque o programa espera coordenadas absolutas.',
      program: `%
O1003 (RECTANGULO INCREMENTAL)
G21 G17 G90 G94
G0 Z5
G0 X0 Y0
G91
G1 Z-0.5 F150
G1 X20 F400
G1 Y10
G1 X-20
G1 Y-10
G90
G0 Z10
M30
%`
    },
    {
      id: 'arcs',
      level: '04 · Intermedio',
      title: 'Arcos G2 y G3 con I/J',
      objective: 'Construir una circunferencia de dos semicircunferencias en el plano XY.',
      concepts: [
        ['G17', 'Selecciona el plano XY.'],
        ['G2', 'Arco horario visto desde el sentido positivo del eje perpendicular al plano.'],
        ['G3', 'Arco antihorario.'],
        ['I / J', 'Desplazamientos al centro del arco desde el punto inicial cuando se usa G91.1.'],
        ['G91.1', 'Modo de centro de arco incremental, usado por defecto en el simulador.']
      ],
      steps: [
        'Coloca el punto inicial en X10 Y0.',
        'Interpreta I-10 J0: el centro está diez milímetros a la izquierda del punto inicial.',
        'Sigue el primer G3 hasta X-10 Y0.',
        'Sigue el segundo G3 hasta regresar a X10 Y0.'
      ],
      observe: [
        'Deben aparecer dos arcos semicirculares que forman un círculo de diámetro 20 mm.',
        'La aproximación gráfica usa pequeños segmentos lineales; el NC original conserva sus bloques G2/G3.',
        'El número de segmentos depende de la tolerancia de cuerda del simulador.'
      ],
      check: 'En G17, ¿qué representan I y J en el modo G91.1?',
      answer: 'Los desplazamientos desde el inicio del arco hasta su centro en X e Y.',
      warning: 'En esta versión la simulación geométrica de arcos se limita al plano G17. G18/G19, macros y transformaciones de control no deben darse por soportados.',
      program: `%
O1004 (DOS SEMICIRCULOS)
G21 G17 G90 G91.1 G94
G0 Z5
G0 X10 Y0
G1 Z-1 F150
G3 X-10 Y0 I-10 J0 F300
G3 X10 Y0 I10 J0
G0 Z10
M30
%`
    },
    {
      id: 'arcs-three-planes',
      level: '04 · Intermedio',
      title: 'Arcos en los tres planos',
      objective: 'Identificar cómo cambia el plano, las letras de centro I/J/K y el eje helicoidal al programar G17, G18 y G19.',
      concepts: [
        ['G17 · XY', 'Arco en XY, eje perpendicular Z; centro con I/J y hélice en Z.'],
        ['G18 · XZ', 'Arco en XZ, eje perpendicular Y; centro con I/K y hélice en Y.'],
        ['G19 · YZ', 'Arco en YZ, eje perpendicular X; centro con J/K y hélice en X.'],
        ['G2 / G3', 'Sentido horario/antihorario visto desde el extremo positivo del eje perpendicular al plano.']
      ],
      steps: [
        'Ejecuta el primer arco y observa cómo se mueve X/Y mientras Z permanece constante.',
        'Al seleccionar G18, identifica que I/K definen el centro y que Y puede moverse como eje helicoidal.',
        'Al seleccionar G19, utiliza J/K para el centro y X como posible eje helicoidal.',
        'Compara el sentido de G2/G3 teniendo en cuenta el eje positivo de cada plano.'
      ],
      observe: [
        'Los tres arcos deben aparecer como segmentos de trayectoria dentro del mismo programa.',
        'G18 produce un arco en XZ y G19 en YZ; el tercer eje se interpola linealmente si se programa.',
        'La dirección se define desde el extremo positivo del eje perpendicular al plano, no desde una vista fija de pantalla.'
      ],
      check: 'En G18, ¿qué letras definen el centro del arco y qué eje puede actuar como hélice?',
      answer: 'I y K definen el centro en X y Z; Y es el eje perpendicular y puede interpolarse como hélice.',
      warning: 'La simulación geométrica usa la convención de los planos principales y aproxima los arcos mediante segmentos. La disponibilidad de G18/G19 y la sintaxis exacta deben validarse en el control concreto.',
      program: `%
O1006 (ARCO EN LOS TRES PLANOS)
G21 G90 G91.1 G94
G17
G0 X10 Y0 Z5
G2 X20 Y0 I5 J0 F300
G18
G0 X10 Y0 Z0
G2 X20 Z0 I5 K0 F300
G19
G0 X0 Y10 Z0
G2 Y20 Z0 J5 K0 F300
G0 Z10
M30
%`
    },
    {
      id: 'multiturn-arcs',
      level: '04 · Intermedio',
      title: 'Arcos de varias vueltas con P',
      objective: 'Comprender cómo P amplía un arco G2/G3 para recorrer varias vueltas completas sin cambiar el centro.',
      concepts: [
        ['P', 'Número total de vueltas solicitado en el perfil tipo LinuxCNC implementado. P1 es una vuelta; P2 son dos.'],
        ['I / J / K', 'Definen el centro del arco en el plano activo. Para varias vueltas se requiere formato de centro.'],
        ['G17 / G18 / G19', 'La extensión P funciona en los tres planos principales del simulador.'],
        ['Límite', 'LogoRaster acepta P entero entre 1 y 32 para mantener acotada la simulación.']
      ],
      steps: [
        'Carga el ejemplo y localiza el bloque G3 con P2.',
        'Observa que el punto inicial y final coinciden, pero la herramienta realiza dos vueltas completas.',
        'Cambia P2 por P1 y vuelve a simular para comparar la longitud.',
        'Prueba P0, P1.5 y P33: el motor debe rechazar esos valores y advertirlo.'
      ],
      observe: [
        'P2 genera dos vueltas totales, no dos vueltas adicionales.',
        'El punto final programado se conserva después de completar las vueltas.',
        'La longitud de trayectoria aumenta con el número de vueltas aunque el inicio y el final sean iguales.'
      ],
      check: 'En este perfil, ¿cuántas vueltas completas representa P2?',
      answer: 'Dos vueltas totales. El valor P cuenta el total de vueltas del arco, por lo que P2 añade una vuelta completa a la trayectoria básica de una vuelta.',
      warning: 'La interpretación de P en G2/G3 depende del control. Esta lección usa una convención tipo LinuxCNC, limitada a P entero de 1 a 32 y formato de centro I/J/K. No presupongas que Fagor, GRBL o cualquier control físico utiliza exactamente la misma semántica.',
      program: `%
O1007 (DOS VUELTAS COMPLETAS)
G21 G17 G90 G91.1 G94
G0 Z5
G0 X10 Y0
G1 Z-0.5 F120
G3 X10 Y0 I-10 J0 P2 F300
G0 Z10
M30
%`
    },
    {
      id: 'timed-dwell',
      level: '05 · Intermedio',
      title: 'Pausas temporizadas G4 y G82',
      objective: 'Distinguir una pausa independiente G4 de la permanencia en el fondo del ciclo G82 y comprobar su efecto en la reproducción.',
      concepts: [
        ['G4', 'Pausa no modal. El eje permanece en la posición actual durante el tiempo indicado.'],
        ['P', 'En el perfil didáctico tipo LinuxCNC, P expresa segundos.'],
        ['G82', 'Taladrado con permanencia en el fondo; P se transforma en un evento de pausa en ese punto.'],
        ['Reproducción', 'La herramienta no se desplaza durante la pausa, pero el reloj continúa avanzando.']
      ],
      steps: [
        'Carga el ejemplo y observa el movimiento hasta el fondo del taladro.',
        'Cuando la herramienta llegue a Z-5, comprueba que permanece inmóvil durante 1,5 segundos.',
        'Observa que después de la pausa comienza la retirada.',
        'Compara el tiempo total con el programa si cambias P1.5 por P3.'
      ],
      observe: [
        'G4 aparece como un evento estacionario asociado a su línea de código.',
        'El cursor de reproducción permanece en la misma coordenada mientras corre la pausa.',
        'El tiempo de G82 incluye la permanencia antes de retirar la herramienta.'
      ],
      check: '¿Qué cambia entre G4 P2 y G82 ... P2?',
      answer: 'G4 ordena una pausa independiente en el bloque donde aparece. G82 ejecuta un ciclo de taladrado y aplica la pausa P al fondo, antes de retirar la herramienta.',
      warning: 'Esta implementación interpreta P en segundos siguiendo un perfil tipo LinuxCNC. Otros controles pueden utilizar unidades o sintaxis diferentes. No ejecutes el ejemplo en una máquina sin verificar el manual del control.',
      program: `%
O1008 (G82 CON PAUSA)
G21 G17 G90 G94 G98
G0 Z5
G0 X10 Y10
G82 Z-5 R2 P1.5 F100
G80
G0 Z10
M30
%`
    },
    {
      id: 'drilling',
      level: '05 · Intermedio',
      title: 'Taladrado G81 y G83',
      objective: 'Comparar taladrado simple y taladrado profundo con picoteo, incluyendo el plano de retorno.',
      concepts: [
        ['G81', 'Taladrado simple hasta Z y retorno.'],
        ['G83', 'Taladrado a picoteo; Q define el incremento de profundidad en el perfil implementado.'],
        ['R', 'Plano de referencia del ciclo.'],
        ['G98', 'Retorno al plano inicial.'],
        ['G99', 'Retorno al plano R.'],
        ['G80', 'Cancela el ciclo fijo modal.']
      ],
      steps: [
        'Sitúa la herramienta en X10 Y10 Z5.',
        'Activa G81 sin repetir X/Y: el ciclo usa la posición XY actual.',
        'Observa el segundo taladro en el bloque X30 Y10; los parámetros modales R y Z se mantienen.',
        'Compara el ciclo G83: cada picoteo intermedio vuelve al plano R.',
        'Localiza G80 después de cada ciclo.'
      ],
      observe: [
        'G81 genera aproximación, descenso de corte y retirada.',
        'G98 vuelve al nivel inicial; G99 vuelve al plano R.',
        'G83 genera avances por incrementos Q con retirada intermedia a R y reentrada próxima a la profundidad anterior.',
        'Las líneas expandidas se atribuyen a la línea original del ciclo para mantener el seguimiento del editor.'
      ],
      check: '¿Qué diferencia principal hay entre G98 y G99?',
      answer: 'G98 retorna al plano inicial del ciclo; G99 retorna al plano R.',
      warning: 'La expansión didáctica cubre G73/G81/G82/G83 en G17. G82 P se incorpora a la reproducción y al tiempo con P en segundos (convención tipo LinuxCNC); verifica la unidad de tu control. G84–G89 y la sincronización de roscado no se simulan. G73/G83 usan una aproximación visual de retirada/reentrada de 0,254 mm.',
      program: `%
O1005 (G81 SIMPLE Y G83 A PICOTEO)
G21 G17 G90 G94 G98
G0 Z5
G0 X10 Y10
G81 Z-5 R2 F120
X30 Y10
G80
G99 G83 X10 Y30 Z-12 R2 Q2 F90
G80
G0 Z10
M5
M30
%`
    }
  ];

  const progressKey = 'logoraster.nc.tutorial-progress.v1';
  let completed = new Set();
  let selected = lessons[0].id;

  try {
    const saved = JSON.parse(localStorage.getItem(progressKey) || '[]');
    if (Array.isArray(saved)) completed = new Set(saved.filter((id) => lessons.some((lesson) => lesson.id === id)));
  } catch (_) {}

  function persist() {
    try { localStorage.setItem(progressKey, JSON.stringify([...completed])); } catch (_) {}
  }

  function renderProgress() {
    const count = completed.size;
    const label = $( 'ncTutorialProgressLabel' );
    const bar = $( 'ncTutorialProgressBar' );
    if (label) label.textContent = count + ' de ' + lessons.length + ' lecciones completadas';
    if (bar) bar.style.width = (100 * count / lessons.length) + '%';
  }

  function renderList() {
    const host = $('ncTutorialList');
    if (!host) return;
    host.innerHTML = lessons.map((lesson, index) =>
      '<button type="button" class="nc-tutorial-row' +
      (lesson.id === selected ? ' selected' : '') +
      '" data-lesson="' + esc(lesson.id) + '">' +
      '<span class="nc-tutorial-row-index">' + String(index + 1).padStart(2, '0') + '</span>' +
      '<span class="nc-tutorial-row-main"><small>' + esc(lesson.level) + '</small><b>' + esc(lesson.title) + '</b></span>' +
      '<span class="nc-tutorial-row-state" aria-label="' + (completed.has(lesson.id) ? 'Completada' : 'Pendiente') + '">' +
      (completed.has(lesson.id) ? '✓' : '○') + '</span></button>'
    ).join('');
    host.querySelectorAll('[data-lesson]').forEach((button) => {
      button.addEventListener('click', () => {
        selected = button.dataset.lesson;
        render();
      });
    });
  }

  function renderDetail() {
    const host = $('ncTutorialDetail');
    if (!host) return;
    const lesson = lessons.find((item) => item.id === selected) || lessons[0];
    const done = completed.has(lesson.id);
    host.innerHTML =
      '<div class="nc-tutorial-meta">' + esc(lesson.level) + ' · LECCIÓN PRÁCTICA</div>' +
      '<h3>' + esc(lesson.title) + '</h3>' +
      '<p class="nc-tutorial-objective">' + esc(lesson.objective) + '</p>' +
      '<div class="nc-tutorial-section"><h4>Conceptos que debes identificar</h4><div class="nc-tutorial-concepts">' +
      lesson.concepts.map(([code, description]) =>
        '<div class="nc-tutorial-concept"><b>' + esc(code) + '</b><span>' + esc(description) + '</span></div>'
      ).join('') + '</div></div>' +
      '<div class="nc-tutorial-section"><h4>Pasos de trabajo</h4><ol class="nc-tutorial-steps">' +
      lesson.steps.map((step) => '<li>' + esc(step) + '</li>').join('') + '</ol></div>' +
      '<div class="nc-tutorial-section"><div class="nc-tutorial-code-heading"><h4>Programa ISO de ejemplo</h4><span>' + lesson.program.split('\n').length + ' líneas</span></div>' +
      '<pre class="nc-tutorial-code">' + esc(lesson.program) + '</pre>' +
      '<button type="button" class="btn primary" id="ncTutorialLoad">Cargar programa en NC Studio</button></div>' +
      '<div class="nc-tutorial-section"><h4>Qué debes comprobar en la simulación</h4><ul class="nc-tutorial-observe">' +
      lesson.observe.map((point) => '<li>' + esc(point) + '</li>').join('') + '</ul></div>' +
      '<div class="nc-tutorial-check"><b>Comprueba que lo has entendido</b><p>' + esc(lesson.check) + '</p><details><summary>Mostrar respuesta explicada</summary><p>' + esc(lesson.answer) + '</p></details></div>' +
      '<p class="nc-tutorial-warning"><b>Atención:</b> ' + esc(lesson.warning) + '</p>' +
      '<div class="nc-tutorial-actions"><button type="button" class="btn secondary" id="ncTutorialComplete">' +
      (done ? 'Marcar como pendiente' : 'Marcar lección completada') + '</button>' +
      '<button type="button" class="btn secondary" id="ncTutorialNext">Siguiente lección →</button></div>';

    $('ncTutorialLoad')?.addEventListener('click', () => {
      const load = window.LogoRasterApp?.loadProgram;
      if (typeof load !== 'function') {
        alert('La función de carga de ejemplos no está disponible en esta versión del editor.');
        return;
      }
      const accepted = window.confirm('El programa actual del editor será reemplazado por el ejemplo de esta lección. ¿Continuar?');
      if (!accepted) return;
      const ok = load(lesson.program);
      if (ok) $('ncLibraryClose')?.click();
    });
    $('ncTutorialComplete')?.addEventListener('click', () => {
      if (completed.has(lesson.id)) completed.delete(lesson.id);
      else completed.add(lesson.id);
      persist();
      render();
    });
    $('ncTutorialNext')?.addEventListener('click', () => {
      const index = lessons.findIndex((item) => item.id === selected);
      selected = lessons[(index + 1) % lessons.length].id;
      render();
    });
  }

  function render() {
    renderProgress();
    renderList();
    renderDetail();
  }

  function open() {
    render();
  }

  window.LogoRasterNCTutorials = { open, lessons: () => lessons.map((lesson) => ({ ...lesson })) };
})();
