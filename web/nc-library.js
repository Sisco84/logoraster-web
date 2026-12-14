/* NC Studio learning reference and user tool library. The catalogue is a teaching aid,
   not a claim that every control implements every listed ISO/controller code. */
(()=>{
  const $=id=>document.getElementById(id);
  const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const entries=[];
  const add=(code,family,title,description,example,compatibility,simulator='Referencia didáctica; no garantiza ejecución ni simulación.')=>entries.push({code,family,title,description,example,compatibility,simulator});
  const g=[
    [0,'Movimiento rápido','Posicionamiento rápido de los ejes. No debe utilizarse para cortar.','G0 X0 Y0 Z5','ISO/Fanuc; GRBL; LinuxCNC; Fagor, con diferencias de trayectoria.','Se interpola como rápido; comprobar movimientos por encima de la pieza.'],
    [1,'Interpolación lineal','Movimiento recto al avance F activo.','G1 X25 Y10 Z-1 F500','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Interpretado por el simulador.'],
    [2,'Arco horario','Interpolación circular en sentido horario, según el plano activo.','G2 X20 Y0 I-5 J0 P2 F300','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','La simulación web aproxima arcos circulares/helicoidales en G17/G18/G19 con I/J, I/K, J/K o R. P admite vueltas múltiples (1–32) con convención tipo LinuxCNC; verificar el control.'],
    [3,'Arco antihorario','Interpolación circular en sentido antihorario.','G3 X0 Y20 I0 J10 P2 F300','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','La simulación web aproxima arcos circulares/helicoidales en G17/G18/G19 con I/J, I/K, J/K o R. P admite vueltas múltiples (1–32) con convención tipo LinuxCNC; verificar el control.'],
    [4,'Pausa temporizada','Pausa no modal; en el perfil didáctico P se interpreta en segundos.','G4 P2','LinuxCNC y controles compatibles; verificar unidad y sintaxis.','Se incorpora como evento estacionario a la reproducción y al tiempo estimado (P en segundos, perfil tipo LinuxCNC).'],
    [5,'Movimiento rápido suavizado','Variante de spline presente en algunos controles.','G5 X20 Y10 I2 J0 P2 Q0','LinuxCNC y controles concretos; no universal.','No interpretado como spline.'],
    [10,'Ajuste de datos','Define datos/offsets mediante parámetros dependientes del control.','G10 L2 P1 X0 Y0 Z0','Fanuc/LinuxCNC y variantes; sintaxis no universal.','Requiere offsets del control.'],
    [17,'Plano XY','Selecciona el plano XY, habitual para arcos en fresado.','G17','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','G17: arcos circulares/helicoidales en XY aproximados mediante segmentos.'],
    [18,'Plano XZ','Selecciona el plano XZ.','G18','ISO/Fanuc; LinuxCNC; Fagor; soporte variable en GRBL.','G18: arcos circulares/helicoidales XZ aproximados mediante segmentos; offsets I/K.'],
    [19,'Plano YZ','Selecciona el plano YZ.','G19','ISO/Fanuc; LinuxCNC; Fagor; soporte variable en GRBL.','G19: arcos circulares/helicoidales YZ aproximados mediante segmentos; offsets J/K.'],
    [20,'Unidades en pulgadas','Interpreta las cotas lineales en pulgadas.','G20','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','El análisis educativo convierte a mm; verificar el intérprete de trayectoria.'],
    [21,'Unidades en milímetros','Interpreta las cotas lineales en milímetros.','G21','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Interpretado en el análisis y CAM de LogoRaster.'],
    [28,'Retorno a referencia','Ordena retorno a posición de referencia; la secuencia depende del control.','G28 G91 Z0 G90','Fanuc/LinuxCNC/controles industriales; no universal.','No se simula la referencia física de máquina.'],
    [30,'Segundo retorno de referencia','Retorno a una segunda posición de referencia.','G30','Controles industriales; sintaxis variable.','No se simula la referencia física.'],
    [40,'Cancelar compensación de radio','Cancela G41/G42.','G40','ISO/Fanuc; GRBL/LinuxCNC con diferencias.','No aplica compensación de radio en el trazado.'],
    [41,'Compensación izquierda','Compensa el radio de herramienta a la izquierda del contorno programado.','G41 D01','ISO/Fanuc; activación y entrada dependen del control.','No calcula compensación de radio en NC Studio.'],
    [42,'Compensación derecha','Compensa el radio de herramienta a la derecha del contorno.','G42 D01','ISO/Fanuc; activación y entrada dependen del control.','No calcula compensación de radio en NC Studio.'],
    [43,'Compensación longitud positiva','Aplica longitud de herramienta desde un corrector H.','G43 H01 Z50','ISO/Fanuc; LinuxCNC y Fagor con sintaxis propia.','Necesita tabla de herramientas y offsets reales.'],
    ['43.1','Compensación dinámica de longitud','Compensación dinámica de longitud en controles que la implementan.','G43.1 Z-120.0','GRBL (configuración concreta), LinuxCNC y otros; verificar versión.','No modela longitud dinámica.'],
    [49,'Cancelar longitud herramienta','Cancela la compensación de longitud activa.','G49','ISO/Fanuc; soporte variable.','No altera la geometría de herramienta del simulador.'],
    [53,'Coordenadas máquina','Ordena un movimiento en el sistema de coordenadas máquina.','G53 G0 Z0','Fanuc/LinuxCNC y controles compatibles.','Requiere conocer el origen máquina; no se reconstruye.'],
    [55,'Origen de trabajo 2','Selecciona el sistema de coordenadas G55.','G55','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Offsets reales no disponibles automáticamente.'],
    [56,'Origen de trabajo 3','Selecciona el sistema de coordenadas G56.','G56','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Offsets reales no disponibles automáticamente.'],
    [57,'Origen de trabajo 4','Selecciona el sistema de coordenadas G57.','G57','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Offsets reales no disponibles automáticamente.'],
    [58,'Origen de trabajo 5','Selecciona el sistema de coordenadas G58.','G58','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Offsets reales no disponibles automáticamente.'],
    [59,'Origen de trabajo 6','Selecciona el sistema de coordenadas G59.','G59','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Offsets reales no disponibles automáticamente.'],
    [61,'Modo de parada exacta','Obliga a completar el movimiento con precisión antes del siguiente bloque.','G61','LinuxCNC/Fanuc y variantes.','No modela aceleraciones ni exact-stop del control.'],
    [64,'Modo trayectoria continua','Permite suavizar la unión entre movimientos.','G64 P0.05','LinuxCNC y controles concretos; no universal.','No simula la dinámica ni el blending del control.'],
    [68,'Rotación de coordenadas','Activa una transformación de rotación del sistema de coordenadas.','G68 X0 Y0 R30','Fanuc y controles compatibles; sintaxis variable.','Transformaciones no aplicadas a la trayectoria.'],
    [69,'Cancelar rotación','Cancela la rotación de coordenadas.','G69','Fanuc y controles compatibles.','Transformaciones no aplicadas.'],
    [73,'Taladrado a alta velocidad','Ciclo fijo de taladrado con picoteo, disponible en ciertos controles.','G73 X10 Y10 Z-12 R2 Q2 F120','Fanuc y controles compatibles; parámetros varían.','G17: LogoRaster expande G73 a movimientos G0/G1 con retirada corta para romper viruta; no reproduce todas las variantes de cada control.'],
    [80,'Cancelar ciclos fijos','Cancela un ciclo de mecanizado fijo activo.','G80','ISO/Fanuc; LinuxCNC; controles compatibles.','Reconocido por el análisis.'],
    [81,'Taladrado simple','Taladrado a profundidad y retorno según plano R.','G81 X10 Y10 Z-8 R2 F100','ISO/Fanuc; parámetros y retorno varían.','G17: expandido a movimientos G0/G1 con aproximación de retorno G98/G99. La sintaxis del control debe validarse.'],
    [82,'Taladrado con pausa','Taladrado con permanencia en el fondo.','G82 X10 Y10 Z-8 R2 P1 F100','LinuxCNC y controles compatibles; verificar unidad de P.','G17: expandido a movimientos G0/G1 y evento G4; P se interpreta en segundos con convención tipo LinuxCNC.'],
    [83,'Taladrado profundo','Taladrado con picoteo para evacuar viruta.','G83 X10 Y10 Z-15 R2 Q2 F100','ISO/Fanuc; Q y retorno dependen del control.','G17: expandido a picoteos G0/G1 con Q y retirada a R entre pasadas. Verifica los parámetros específicos del control.'],
    [84,'Roscado rígido','Ciclo de roscado sincronizado con el husillo.','G84 X10 Y10 Z-10 R2 F1.25','Fanuc y controles compatibles; requiere sincronización.','Ciclo no expandido ni sincronizado.'],
    [85,'Escariado','Ciclo de escariado; el comportamiento de retorno depende del control.','G85 X10 Y10 Z-8 R2 F80','ISO/Fanuc; variantes de retorno.','Ciclo no expandido.'],
    [86,'Mandrinado con parada','Ciclo de mandrinado con parada de husillo según control.','G86 X10 Y10 Z-8 R2 F80','Fanuc y controles compatibles.','Ciclo no expandido.'],
    [87,'Mandrinado de retroceso','Ciclo de mandrinado con retroceso especial.','G87 X10 Y10 Z-8 R2 F80','Controles industriales; sintaxis variable.','Ciclo no expandido.'],
    [88,'Mandrinado con pausa','Ciclo de mandrinado con permanencia.','G88 X10 Y10 Z-8 R2 P1 F80','Fanuc y controles compatibles.','Ciclo no expandido.'],
    [89,'Mandrinado con retorno','Ciclo de mandrinado con permanencia y retorno programado.','G89 X10 Y10 Z-8 R2 P1 F80','Fanuc y controles compatibles.','Ciclo no expandido.'],
    [90,'Programación absoluta','Las coordenadas se miden desde el origen activo.','G90 G1 X20 Y10','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Interpretado por el analizador y simulador.'],
    [91,'Programación incremental','Las coordenadas representan desplazamientos desde la posición actual.','G91 G1 X5 Y0','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Interpretado por el analizador y simulador.'],
    [90.1,'Centro de arco absoluto','Interpreta I/J como coordenadas absolutas del centro del arco.','G90.1 G2 X20 Y0 I10 J0','LinuxCNC y otros controles; no universal.','Interpretado solo para arcos XY G17.'],
    [91.1,'Centro de arco incremental','Interpreta I/J como desplazamientos desde el inicio del arco.','G91.1 G2 X20 Y0 I5 J0','ISO/Fanuc y controles compatibles; verificar el control.','Modo incremental predeterminado del simulador para arcos XY.'],
    [92,'Desplazamiento de origen','Establece un desplazamiento lógico de coordenadas; su semántica varía.','G92 X0 Y0 Z0','ISO/Fanuc; GRBL; LinuxCNC; Fagor con diferencias.','Se aplica el desplazamiento lógico durante el análisis.'],
    [92.1,'Cancelar desplazamiento G92','Cancela el desplazamiento lógico establecido mediante G92.','G92.1','LinuxCNC y controles compatibles; verificar el control.','Cancela el offset lógico en el analizador.'],
    [93,'Avance inverso','Interpreta F como inverso del tiempo de movimiento, no como mm/min.','G93 G1 X10 Y0 F2','Fanuc/LinuxCNC y controles compatibles.','La estimación simple de tiempo no lo convierte.'],
    [94,'Avance por minuto','F se expresa como unidades lineales por minuto.','G94 G1 X10 F500','ISO/Fanuc; GRBL; LinuxCNC; Fagor.','Interpretado como modo de avance habitual.'],
    [95,'Avance por revolución','F se expresa por revolución del husillo.','G95 G1 Z-10 F0.2','Fanuc/LinuxCNC y controles compatibles.','Requiere sincronización RPM para estimar tiempo.'],
    [96,'Velocidad superficial constante','S se interpreta como velocidad de corte superficial.','G96 S180','Tornos CNC y controles que lo admiten.','No se calcula velocidad variable del husillo.'],
    [97,'RPM constantes','S se interpreta como revoluciones por minuto.','G97 S8000','Tornos/Fanuc y controles compatibles.','S se muestra como RPM declaradas.'],
    [98,'Retorno a nivel inicial','En ciclos fijos, retorna al nivel inicial; en otros controles puede tener otro uso.','G98 G81 X10 Y10 Z-5 R2 F100','Fanuc/LinuxCNC; depende del ciclo y control.','No expande ciclos.'],
    [99,'Retorno a plano R','En ciclos fijos, retorna al plano R; semántica dependiente del control.','G99 G81 X10 Y10 Z-5 R2 F100','Fanuc/LinuxCNC; depende del ciclo y control.','No expande ciclos.']
  ];
  g.forEach(([n,t,d,e,c,s])=>add('G'+n,'G · Preparación',t,d,e,c,s));
  const m=[
    [0,'Parada obligatoria','Detiene el programa y espera intervención del operador.','M0','ISO/Fanuc; GRBL/LinuxCNC según firmware.'],
    [1,'Parada opcional','Se detiene solo si la parada opcional está habilitada.','M1','ISO/Fanuc; implementación del control.'],
    [2,'Fin de programa','Finaliza el programa.','M2','ISO/Fanuc; GRBL/LinuxCNC con diferencias.'],
    [3,'Husillo horario','Activa el husillo en sentido horario.','M3 S10000','ISO/Fanuc; GRBL; LinuxCNC; Fagor.'],
    [4,'Husillo antihorario','Activa el husillo en sentido antihorario.','M4 S10000','ISO/Fanuc; GRBL; LinuxCNC; Fagor.'],
    [5,'Parar husillo','Desactiva el husillo.','M5','ISO/Fanuc; GRBL; LinuxCNC; Fagor.'],
    [6,'Cambio de herramienta','Solicita cambio de herramienta; puede requerir parada y macro.','T2 M6','Fanuc/LinuxCNC/Fagor; GRBL depende de firmware/macros.'],
    [7,'Refrigerante niebla','Activa refrigeración tipo niebla.','M7','Fanuc/LinuxCNC; GRBL según configuración.'],
    [8,'Refrigerante','Activa refrigeración por inundación.','M8','Fanuc/LinuxCNC; GRBL según configuración.'],
    [9,'Parar refrigerante','Desactiva refrigeración.','M9','ISO/Fanuc; GRBL; LinuxCNC.'],
    [19,'Orientar husillo','Orienta el husillo a un ángulo definido por el control.','M19','Fanuc y controles industriales; parámetros varían.'],
    [30,'Fin y reinicio','Finaliza y rebobina/reinicia el programa.','M30','ISO/Fanuc; GRBL; LinuxCNC; Fagor.'],
    [48,'Habilitar overrides','Habilita overrides de avance/velocidad en controles que lo admiten.','M48','LinuxCNC/Fanuc y variantes.'],
    [49,'Deshabilitar overrides','Deshabilita overrides de avance/velocidad en ciertos controles.','M49','LinuxCNC/Fanuc y variantes.'],
    [98,'Llamada a subprograma','Llama a un subprograma; sintaxis y repetición dependen del control.','M98 P1000 L2','Fanuc y controles compatibles.'],
    [99,'Retorno de subprograma','Retorna desde el subprograma llamado.','M99','Fanuc y controles compatibles.']
  ];
  m.forEach(([n,t,d,e,c])=>add('M'+n,'M · Miscelánea',t,d,e,c,'El simulador puede no ejecutar la función auxiliar ni su hardware asociado.'));
  const words=[
    ['X','Dirección del eje X','Posición o desplazamiento del eje X.','G1 X25 F500'],
    ['Y','Dirección del eje Y','Posición o desplazamiento del eje Y.','G1 Y12'],
    ['Z','Dirección del eje Z','Posición o desplazamiento del eje Z. En fresado suele ser el eje de profundidad.','G1 Z-1 F200'],
    ['A/B/C','Ejes rotativos','Direcciones angulares; unidades y cinemática dependen del control.','G1 A90'],
    ['I/J/K','Centro de arco','Desplazamientos al centro del arco desde el inicio, según plano y modo de centro.','G2 X10 Y0 I5 J0'],
    ['R','Radio de arco','Define radio de arco en controles que admiten esta sintaxis; signo puede seleccionar arco mayor/menor.','G2 X10 Y0 R5'],
    ['F','Avance','Velocidad de avance; su unidad depende de G93/G94/G95 y del control.','G1 X20 F600'],
    ['S','Husillo','Velocidad o consigna del husillo; depende de G96/G97 y del control.','M3 S10000'],
    ['T','Herramienta','Número de herramienta solicitado.','T1 M6'],
    ['N','Número de bloque','Identificador de línea o bloque, útil para referencias y saltos.','N120 G1 X10'],
    ['P','Parámetro','Tiempo, número de subprograma, vueltas de arco u otro parámetro según instrucción y control.','G3 X10 Y0 I-10 J0 P2'],
    ['Q','Parámetro Q','Profundidad de picoteo u otro parámetro de ciclo/control.','G83 Z-12 Q2'],
    ['L','Repeticiones','Número de repeticiones en ciclos o subprogramas, según control.','M98 P1000 L3'],
    ['D/H','Correctores','Índices de corrector de radio (D) o longitud (H), según control.','G43 H1'],
    ['O','Número de programa','Identificador de programa en controles que usan formato O.','O1001']
  ];
  words.forEach(([code,t,d,e])=>add(code,'Direcciones · palabras',t,d,e,'Palabra ISO común; interpretación dependiente del bloque y del control.','El visor puede mostrar la palabra, pero no implica que la función esté implementada.'));
  // Coverage is mapped to the behaviour of LogoRaster's current parser
  // (engine/gcode_simulator.py), not to a promise about a physical controller.
  const trajectoryCodes=new Set(['G0','G1','G4','G17','G18','G19','G20','G21','G73','G81','G82','G83','G90','G91','G92','G92.1']);
  const partialCodes=new Set(['G2','G3','G90.1','G91.1','I/J/K','R','P']);
  const recognisedCodes=new Set(['G40','G49','G80','G94']);
  const warningCodes=new Set(['G10','G28','G30','G41','G42','G43','G44','G53','G54','G55','G56','G57','G58','G59']);
  function supportFor(item){
    const code=String(item.code).toUpperCase();
    if(trajectoryCodes.has(code)||['X','Y','Z','F'].includes(code))return {id:'trajectory',label:'Interviene en trayectoria/avance'};
    if(partialCodes.has(code))return {id:'partial',label:'Parcial: solo en supuestos concretos'};
    if(recognisedCodes.has(code))return {id:'recognised',label:'Reconocido; sin efecto geométrico'};
    if(warningCodes.has(code))return {id:'warning',label:'Advertencia; no se simula'};
    return {id:'reference',label:'Solo referencia didáctica'};
  }
  const controllerProfiles={
    all:{label:'Todos los controles',tokens:[],note:'Vista general. La compatibilidad escrita en cada ficha es orientativa y no valida una versión o máquina concreta.'},
    fagor:{label:'Fagor',tokens:['fagor'],note:'Se muestran fichas cuya nota de compatibilidad menciona Fagor. Revisa la generación y el modelo del control.'},
    fanuc:{label:'Fanuc',tokens:['fanuc'],note:'Se muestran fichas cuya nota menciona Fanuc o ISO/Fanuc. Los ciclos, parámetros y opciones varían según la serie.'},
    grbl:{label:'GRBL',tokens:['grbl'],note:'Se muestran fichas que mencionan GRBL. La compatibilidad depende de firmware, configuración y remitente.'},
    linuxcnc:{label:'LinuxCNC',tokens:['linuxcnc'],note:'Se muestran fichas que mencionan LinuxCNC. Comprueba la versión y los ajustes INI/HAL de la máquina.'},
    siemens:{label:'Siemens',tokens:['siemens'],note:'El catálogo actual todavía no dispone de fichas con compatibilidad Siemens documentada. No extrapoles automáticamente la sintaxis Fanuc/ISO.'}
  };
  function controllerMatches(item,profile){
    const config=controllerProfiles[profile]||controllerProfiles.all;
    if(!config.tokens.length)return true;
    const source=String(item.compatibility||'').toLowerCase();
    return config.tokens.some(token=>source.includes(token));
  }
  const exercises=[
    {level:'Inicial',title:'Movimiento lineal',prompt:'¿Qué código ordena un desplazamiento recto al avance F activo?',options:['G0','G1','G2','M3'],answer:1,explanation:'G1 es la interpolación lineal al avance programado. G0 se utiliza para posicionamiento rápido y no debe emplearse como movimiento de corte.',example:'G21 G90\nG0 Z5\nG1 X20 Y10 Z-1 F500\nG0 Z5\nM30'},
    {level:'Inicial',title:'Coordenadas absolutas e incrementales',prompt:'Con G91 activo, ¿cómo se interpreta X10?',options:['Como la coordenada absoluta X=10','Como un desplazamiento de +10 desde la posición actual','Como una velocidad de avance','Como el centro de un arco'],answer:1,explanation:'G91 activa el modo incremental: X10 suma 10 unidades a la posición actual. G90 vuelve al modo absoluto.',example:'G21 G90\nG0 X10 Y10 Z5\nG91 G1 X10 F400\nG90\nG0 Z5\nM30'},
    {level:'Intermedio',title:'Arcos en el plano XY',prompt:'¿Qué plano está implementado para aproximar arcos G2/G3 en el simulador actual?',options:['G17 · XY','G18 · XZ','G19 · YZ','G20 · pulgadas'],answer:0,explanation:'El simulador aproxima arcos G2/G3 en el plano G17/G18/G19 (XY/XZ/YZ), usando I/J, I/K o J/K, o R. El tercer eje se interpola linealmente para permitir arcos helicoidales.',example:'G21 G90 G17\nG0 X0 Y0 Z5\nG1 Z-1 F200\nG2 X20 Y0 I10 J0 F300\nG0 Z5\nM30'},
    {level:'Intermedio',title:'Ciclo de taladrado G83',prompt:'¿Qué hace el parámetro Q en G83 dentro del subconjunto de simulación ISO de LogoRaster?',options:['Define el diámetro de herramienta','Define la profundidad incremental de cada picoteo','Selecciona el plano XZ','Activa la refrigeración'],answer:1,explanation:'En el perfil G17 de LogoRaster, G83 se expande en picoteos G0/G1: Q indica el incremento de profundidad y cada picoteo intermedio vuelve al plano R. Es una expansión para trayectoria y simulación, no un postprocesador certificado para todos los controles.',example:'G21 G90 G17 G94\nG0 X10 Y10 Z5\nG98 G81 Z-5 R2 F100\nG80\nG99 G83 X20 Y10 Z-12 R2 Q2 F100\nG80\nG0 Z10\nM5\nM30'},
    {level:'Intermedio',title:'Desplazamiento lógico G92',prompt:'¿Qué hace G92.1 en el analizador de LogoRaster?',options:['Activa pulgadas','Cancela el desplazamiento lógico definido por G92','Inicia un ciclo de taladrado','Selecciona el plano XZ'],answer:1,explanation:'G92 establece un desplazamiento lógico de coordenadas. G92.1 cancela ese desplazamiento en el analizador. La referencia y los offsets físicos siguen dependiendo del control.',example:'G21 G90\nG0 X10 Y10 Z5\nG92 X0 Y0\nG1 X5 F300\nG92.1\nG0 Z5\nM30'}
  ];
  let exerciseIndex=0,exerciseScore=0,exerciseChoice=null,exerciseFeedback='';
  const completedExercises=new Set();
  function renderExercise(){
    const item=exercises[exerciseIndex];
    $('ncExerciseProgress').textContent='Ejercicio '+(exerciseIndex+1)+' de '+exercises.length+' · Aciertos '+exerciseScore+'/'+exercises.length;
    $('ncExerciseCard').innerHTML='<div class="nc-exercise-meta">'+esc(item.level)+' · PRÁCTICA GUIADA</div><h3>'+esc(item.title)+'</h3><p>'+esc(item.prompt)+'</p><div class="nc-exercise-options">'+item.options.map((option,index)=>'<label class="nc-exercise-option"><input type="radio" name="ncExerciseChoice" value="'+index+'" '+(exerciseChoice===index?'checked':'')+' '+(completedExercises.has(exerciseIndex)?'disabled':'')+'><span>'+esc(option)+'</span></label>').join('')+'</div><div class="nc-exercise-feedback" id="ncExerciseFeedback" role="status">'+esc(exerciseFeedback)+'</div><div class="nc-exercise-actions"><button type="button" class="btn secondary" id="ncExerciseInsert">Insertar práctica en NC Studio</button><button type="button" class="btn primary" id="ncExerciseCheck">'+(completedExercises.has(exerciseIndex)?'Siguiente ejercicio':'Comprobar respuesta')+'</button></div>';
    $('ncExerciseCheck').addEventListener('click',()=>{
      if(completedExercises.has(exerciseIndex)){
        exerciseIndex=(exerciseIndex+1)%exercises.length;exerciseChoice=null;exerciseFeedback='';renderExercise();return;
      }
      if(exerciseChoice===null){exerciseFeedback='Selecciona una respuesta antes de comprobarla.';renderExercise();return;}
      if(exerciseChoice===item.answer){completedExercises.add(exerciseIndex);exerciseScore=completedExercises.size;exerciseFeedback='¡Correcto! '+item.explanation;}
      else{exerciseFeedback='No es correcto todavía. Vuelve a revisar la pregunta e inténtalo de nuevo.';}
      renderExercise();
    });
    $('ncExerciseCard').querySelectorAll('input[name="ncExerciseChoice"]').forEach(input=>input.addEventListener('change',()=>{exerciseChoice=Number(input.value);exerciseFeedback='';}));
    $('ncExerciseInsert').addEventListener('click',()=>{
      if(window.LogoRasterApp?.insertSnippet){window.LogoRasterApp.insertSnippet(item.example);close();}
      else alert('No se pudo acceder al editor NC Studio.');
    });
  }
  const key='logoraster.nc.tools.v1';
  const selectedKey=key+'.selected';
  const defaults=[
    ...[30,60,90,120].map(angle=>({id:'seed-v'+angle,name:'V-bit '+angle+'° · Ø3.175',type:'V-bit',diameter:3.175,angle,tip:0.2,cutLength:12,shank:3.175,totalLength:38})),
    ...[1.5,3.175,6].map(diameter=>({id:'seed-flat-'+String(diameter).replace('.','-'),name:'Plana · Ø'+diameter,type:'flat',diameter,angle:90,tip:0,cutLength:12,shank:diameter,totalLength:38})),
    ...[1.5,3.175].map(diameter=>({id:'seed-ball-'+String(diameter).replace('.','-'),name:'Esférica · Ø'+diameter,type:'ball',diameter,angle:90,tip:diameter,cutLength:12,shank:diameter,totalLength:38}))
  ];
  let tools=defaults.map(t=>({...t,cutProfiles:{}}));
  try{
    const saved=JSON.parse(localStorage.getItem(key)||'null');
    if(Array.isArray(saved)&&saved.length)tools=saved.map(t=>({...t,cutProfiles:t.cutProfiles||{}}));
  }catch(_){}
  const materials=[
    {id:'birch-plywood',label:'Contrachapado de abedul'},
    {id:'solid-hardwood',label:'Madera dura maciza'},
    {id:'solid-softwood',label:'Madera blanda maciza'},
    {id:'mdf',label:'MDF / DM'},
    {id:'plastics',label:'Plásticos'},
    {id:'aluminium',label:'Aluminio'},
    {id:'custom',label:'Otro material'}
  ];
  let selectedCode=0,selectedTool=tools[0]?.id||null,tab='codes',selectedMaterial='birch-plywood',activeCutProfiles={};
  try{
    const previousSelection=localStorage.getItem(selectedKey);
    if(previousSelection&&tools.some(item=>item.id===previousSelection))selectedTool=previousSelection;
  }catch(_){}
  function showCode(item){
    const support=supportFor(item);
    $('ncLibraryDetail').innerHTML='<div class="nc-library-code">'+esc(item.code)+'</div><div class="nc-support-pill level-'+support.id+'">'+esc(support.label)+'</div><h3>'+esc(item.title)+'</h3><p>'+esc(item.description)+'</p><div class="nc-library-detail-label">Ejemplo</div><pre>'+esc(item.example)+'</pre><button type="button" class="btn primary nc-insert-example" data-insert-example="'+esc(item.example)+'">Insertar ejemplo en NC Studio</button><div class="nc-library-detail-label">Compatibilidad orientativa</div><p>'+esc(item.compatibility)+'</p><div class="nc-library-detail-label">En LogoRaster NC Studio</div><p>'+esc(item.simulator)+'</p><p class="nc-library-caution">Importante: un código ISO no garantiza idéntico comportamiento en todos los controles. Comprueba siempre el manual de la máquina y valida el programa en su control.</p>';
    $('ncLibraryDetail').querySelector('[data-insert-example]')?.addEventListener('click',e=>{const snippet=e.currentTarget.dataset.insertExample;if(window.LogoRasterApp?.insertSnippet){window.LogoRasterApp.insertSnippet(snippet);close();}else alert('No se pudo acceder al editor NC Studio.');});
  }
  function renderCodes(){
    const q=$('ncLibrarySearch').value.trim().toLowerCase(),family=$('ncLibraryFilter').value,profile=$('ncLibraryController').value,level=$('ncLibrarySupport').value;
    const filtered=entries.map((item,index)=>({...item,index,support:supportFor(item)})).filter(item=>(family==='all'||item.family===family)&&controllerMatches(item,profile)&&(level==='all'||item.support.id===level)&&(!q||[item.code,item.title,item.description,item.example,item.compatibility].join(' ').toLowerCase().includes(q)));
    $('ncLibraryProfileNote').textContent=controllerProfiles[profile]?.note||controllerProfiles.all.note;
    $('ncLibraryCount').textContent=filtered.length+' de '+entries.length+' referencias';
    $('ncLibraryList').innerHTML=filtered.map(item=>'<button type="button" class="nc-code-row'+(item.index===selectedCode?' selected':'')+'" data-index="'+item.index+'"><b>'+esc(item.code)+'</b><span>'+esc(item.title)+'</span><small>'+esc(item.family)+' · '+esc(item.support.label)+'</small></button>').join('')||'<p class="muted">No hay códigos que coincidan.</p>';
    $('ncLibraryList').querySelectorAll('[data-index]').forEach(el=>el.addEventListener('click',()=>{selectedCode=Number(el.dataset.index);showCode(entries[selectedCode]);renderCodes();}));
    if(filtered.length){if(!filtered.some(item=>item.index===selectedCode))selectedCode=filtered[0].index;showCode(entries[selectedCode]);}
    if(!filtered.length)$('ncLibraryDetail').innerHTML='<p class="muted">Selecciona otra categoría o modifica la búsqueda.</p>';
  }
  const cloudMetaKey='logoraster.nc.tools.cloud.v1';
  function setCloudStatus(message,kind='info'){
    const status=$('ncToolCloudStatus');
    if(status){status.textContent=message;status.dataset.state=kind;}
  }
  function readCsrfCookie(){
    const match=document.cookie.split(';').map(part=>part.trim()).find(part=>part.startsWith('lr_csrf='));
    return match?decodeURIComponent(match.slice('lr_csrf='.length)):'';
  }
  async function cloudRequest(method='GET',body=null){
    const headers={Accept:'application/json'};
    if(body!==null){headers['Content-Type']='application/json';headers['X-CSRF-Token']=readCsrfCookie();}
    const response=await fetch('/api/tool-library',{method,credentials:'same-origin',headers,body:body===null?undefined:JSON.stringify(body)});
    const result=await response.json().catch(()=>({detail:'Respuesta no válida del servidor.'}));
    if(!response.ok)throw new Error(typeof result.detail==='string'?result.detail:(response.status===401?'Inicia sesión con una cuenta para sincronizar.':'No se pudo sincronizar la biblioteca.'));
    return result;
  }
  function persist(){
    try{
      localStorage.setItem(key,JSON.stringify(tools));
      if(selectedTool)localStorage.setItem(selectedKey,selectedTool);
      else localStorage.removeItem(selectedKey);
      setCloudStatus('Cambios guardados en este navegador. Aún no se han enviado a tu cuenta.','pending');
    }catch(_){alert('No se pudo guardar la biblioteca en este navegador. Comprueba el almacenamiento disponible.');}
  }
  async function pushToolLibrary(){
    const button=$('ncToolCloudPush'),pullButton=$('ncToolCloudPull');
    button.disabled=true;pullButton.disabled=true;setCloudStatus('Comprobando la revisión de tu cuenta…');
    try{
      const remote=await cloudRequest('GET');
      if(remote.revision>0&&!window.confirm('La cuenta ya tiene una biblioteca (revisión '+remote.revision+'). ¿Quieres sustituirla por la biblioteca de este dispositivo?')){
        setCloudStatus('No se han realizado cambios. La biblioteca de la cuenta sigue intacta.','info');
        return;
      }
      const saved=await cloudRequest('PUT',{revision:remote.revision,tools});
      localStorage.setItem(cloudMetaKey,JSON.stringify({revision:saved.revision,tools:saved.tools}));
      setCloudStatus('Biblioteca subida a tu cuenta · revisión '+saved.revision+' · '+saved.tools.length+' herramientas.','success');
    }catch(error){setCloudStatus(error.message,'error');}
    finally{button.disabled=false;pullButton.disabled=false;}
  }
  async function pullToolLibrary(){
    const button=$('ncToolCloudPush'),pullButton=$('ncToolCloudPull');
    button.disabled=true;pullButton.disabled=true;setCloudStatus('Descargando la biblioteca de tu cuenta…');
    try{
      const remote=await cloudRequest('GET');
      if(remote.revision===0){setCloudStatus('Tu cuenta todavía no tiene una biblioteca sincronizada. Sube primero la de este dispositivo.','pending');return;}
      if(!window.confirm('Se reemplazará la biblioteca de este dispositivo por la revisión '+remote.revision+' de tu cuenta. ¿Continuar?')){
        setCloudStatus('No se han realizado cambios. La biblioteca local sigue intacta.','info');
        return;
      }
      tools=remote.tools.map(tool=>({...tool,cutProfiles:tool.cutProfiles||{}}));
      selectedTool=tools.some(tool=>tool.id===selectedTool)?selectedTool:(tools[0]?.id||null);
      localStorage.setItem(key,JSON.stringify(tools));
      if(selectedTool)localStorage.setItem(selectedKey,selectedTool);else localStorage.removeItem(selectedKey);
      localStorage.setItem(cloudMetaKey,JSON.stringify({revision:remote.revision,tools:remote.tools}));
      renderTools();loadToolForm();
      setCloudStatus('Biblioteca restaurada desde tu cuenta · revisión '+remote.revision+' · '+tools.length+' herramientas.','success');
    }catch(error){setCloudStatus(error.message,'error');}
    finally{button.disabled=false;pullButton.disabled=false;}
  }
  function renderTools(){
    $('ncToolLibraryList').innerHTML=tools.map(t=>'<button type="button" class="nc-tool-row'+(t.id===selectedTool?' selected':'')+'" data-id="'+esc(t.id)+'"><b>'+esc(t.name)+'</b><small>'+esc(({ 'V-bit':'Fresa en V','flat':'Plana','ball':'Esférica'}[t.type]||t.type))+' · Ø '+esc(t.diameter)+' mm · '+Object.keys(t.cutProfiles||{}).length+' perfiles de material</small></button>').join('')||'<p class="muted">Todavía no hay herramientas guardadas.</p>';
    $('ncToolLibraryList').querySelectorAll('[data-id]').forEach(el=>el.addEventListener('click',()=>{
      selectedTool=el.dataset.id;
      try{localStorage.setItem(selectedKey,selectedTool);}catch(_){}
      loadToolForm();renderTools();
    }));
  }
  function loadToolForm(){
    const t=tools.find(item=>item.id===selectedTool);
    $('ncToolName').value=t?.name||'';
    $('ncToolKind').value=t?.type||'V-bit';
    $('ncToolDiameter').value=t?.diameter??3.175;
    $('ncToolAngleLib').value=t?.angle??120;
    $('ncToolTipLib').value=t?.tip??0.2;
    $('ncToolCutLib').value=t?.cutLength??12;
    $('ncToolShankLib').value=t?.shank??3.175;
    $('ncToolTotalLib').value=t?.totalLength??38;
    activeCutProfiles={...(t?.cutProfiles||{})};
    $('ncToolMaterial').value=selectedMaterial;
    $('ncToolAngleLib').disabled=$('ncToolKind').value!=='V-bit';
    $('ncToolTipLib').disabled=$('ncToolKind').value==='flat';
    loadMaterialParams();
    syncToolApplyCompatibility(window.LogoRasterApp?.getActiveMode?.()||'nc');
  }
  function captureMaterialParams(){
    const keys=['spindleRpm','feedXY','plunge','stepDown','stepOver'];
    const profile={};
    for(const key of keys){
      const raw=$('ncParam'+key[0].toUpperCase()+key.slice(1)).value.trim();
      if(raw!==''){
        const value=Number(raw);
        if(Number.isFinite(value)&&value>0)profile[key]=value;
      }
    }
    const source=$('ncParamSource').value.trim();
    if(source)profile.source=source;
    if(Object.keys(profile).length)activeCutProfiles[selectedMaterial]=profile;
    else delete activeCutProfiles[selectedMaterial];
  }
  function loadMaterialParams(){
    const profile=activeCutProfiles[selectedMaterial]||{};
    $('ncParamSpindleRpm').value=profile.spindleRpm??'';
    $('ncParamFeedXY').value=profile.feedXY??'';
    $('ncParamPlunge').value=profile.plunge??'';
    $('ncParamStepDown').value=profile.stepDown??'';
    $('ncParamStepOver').value=profile.stepOver??'';
    $('ncParamSource').value=profile.source??'';
  }
  function open(which='codes'){
    tab=which;$('ncLibraryBackdrop').hidden=false;
    $('ncLibraryBackdrop').dataset.tab=which;
    const mode=window.LogoRasterApp?.getActiveMode?.()||'nc';
    $('ncLibraryBackdrop').dataset.context=mode;
    const title=$('ncLibraryTitle');
    const header=$('ncLibraryBackdrop').querySelector('.nc-library-header');
    const kicker=header?.querySelector('.panel-kicker');
    const description=header?.querySelector('p');
    const applyCam=$('ncToolApplyCam'),applyNc=$('ncToolApply');
    if(which==='tools'){
      if(title)title.textContent='Gestor de herramientas';
      if(kicker)kicker.textContent='BIBLIOTECA CAM · COMPARTIDA';
      const contextLabel=mode==='vcarve'?'V-Carve':mode==='zdepth'?'Z-Depth':'NC Studio';
      if(description)description.textContent='Biblioteca única para V-Carve, Z-Depth y NC Studio. Espacio activo: '+contextLabel+'. Selecciona, duplica o edita una herramienta y aplícala al proceso.';
      if(applyCam){
        applyCam.hidden=mode==='nc';
        applyCam.textContent=mode==='vcarve'?'Aplicar a V-Carve':'Aplicar a Z-Depth';
      }
      if(applyNc)applyNc.hidden=mode!=='nc';
      syncToolApplyCompatibility(mode);
    }else{
      if(title)title.textContent='Biblioteca CNC';
      if(kicker)kicker.textContent='NC STUDIO · AULA CNC';
      if(description)description.textContent='Consulta códigos, aprende su función y gestiona las herramientas de simulación.';
      if(applyCam){applyCam.hidden=false;applyCam.textContent='Aplicar herramienta a CAM';}
      if(applyNc)applyNc.hidden=false;
    }
    document.querySelectorAll('[data-nc-library-tab]').forEach(b=>b.classList.toggle('active',b.dataset.ncLibraryTab===which));
    $('ncCodesPane').hidden=which!=='codes';$('ncToolsPane').hidden=which!=='tools';$('ncExercisesPane').hidden=which!=='exercises';$('ncTutorialsPane').hidden=which!=='tutorials';
    if(which==='codes'){renderCodes();$('ncLibrarySearch').focus();}
    else if(which==='tools'){if(!selectedTool&&tools.length)selectedTool=tools[0].id;renderTools();loadToolForm();syncToolApplyCompatibility(mode);}
    else if(which==='tutorials'){window.LogoRasterNCTutorials?.open();}
    else{renderExercise();}
  }
  function syncToolApplyCompatibility(mode){
    const button=$('ncToolApplyCam');
    if(!button)return;
    const type=$('ncToolKind')?.value||'V-bit';
    const compatible=mode!=='vcarve'||type==='V-bit';
    button.disabled=!compatible;
    button.title=compatible?'Aplicar la geometría y los parámetros disponibles al motor activo.':
      'V-Carve requiere una fresa en V. Cambia a Z-Depth para aplicar una fresa plana o esférica.';
  }
  function close(){$('ncLibraryBackdrop').hidden=true;}
  const duplicate=document.createElement('button');
  duplicate.type='button';duplicate.id='ncToolDuplicate';duplicate.className='btn secondary';
  duplicate.textContent='Duplicar';
  duplicate.title='Crear una copia independiente de la herramienta seleccionada';
  $('ncToolNew').insertAdjacentElement('afterend',duplicate);
  duplicate.addEventListener('click',()=>{
    const source=tools.find(item=>item.id===selectedTool);
    if(!source){alert('Selecciona una herramienta para duplicar.');return;}
    const copy={...source,id:'tool-'+Date.now(),name:String(source.name||'Herramienta')+' · copia',
      cutProfiles:{...(source.cutProfiles||{})}};
    tools.push(copy);selectedTool=copy.id;persist();renderTools();loadToolForm();
    $('ncToolName').focus();$('ncToolName').select();
  });
  $('ncLibraryOpen').addEventListener('click',()=>open('codes'));
  $('ncToolToggle').addEventListener('click',()=>open('tools'));
  ['vOpenToolLibrary','zOpenToolLibrary'].forEach(id=>{
    const button=$(id);
    if(button)button.addEventListener('click',()=>open('tools'));
  });
  $('ncLibraryClose').addEventListener('click',close);
  $('ncLibraryBackdrop').addEventListener('click',e=>{if(e.target===$('ncLibraryBackdrop'))close();});
  document.querySelectorAll('[data-nc-library-tab]').forEach(b=>b.addEventListener('click',()=>open(b.dataset.ncLibraryTab)));
  $('ncLibrarySearch').addEventListener('input',renderCodes);
  $('ncLibraryFilter').addEventListener('change',renderCodes);
  $('ncLibraryController').addEventListener('change',renderCodes);
  $('ncLibrarySupport').addEventListener('change',renderCodes);
  $('ncToolKind').addEventListener('change',()=>{
    $('ncToolAngleLib').disabled=$('ncToolKind').value!=='V-bit';
    $('ncToolTipLib').disabled=$('ncToolKind').value==='flat';
    syncToolApplyCompatibility(window.LogoRasterApp?.getActiveMode?.()||'nc');
  });
  $('ncToolMaterial').addEventListener('change',()=>{
    captureMaterialParams();selectedMaterial=$('ncToolMaterial').value;loadMaterialParams();
  });
  $('ncToolCloudPush').addEventListener('click',pushToolLibrary);
  $('ncToolCloudPull').addEventListener('click',pullToolLibrary);
  $('ncToolNew').addEventListener('click',()=>{selectedTool=null;loadToolForm();$('ncToolName').focus();});
  $('ncToolSave').addEventListener('click',()=>{
    const name=$('ncToolName').value.trim(),diameter=Number($('ncToolDiameter').value),cutLength=Number($('ncToolCutLib').value);
    if(!name||!Number.isFinite(diameter)||diameter<=0||!Number.isFinite(cutLength)||cutLength<=0){alert('Indica un nombre, diámetro y longitud de corte válidos.');return;}
    const type=$('ncToolKind').value,angle=Number($('ncToolAngleLib').value),tip=Number($('ncToolTipLib').value);
    if(type==='V-bit'&&(!Number.isFinite(angle)||angle<=0||angle>=180)){alert('El ángulo V debe estar entre 0° y 180°.');return;}
    captureMaterialParams();
    const item={id:selectedTool||('tool-'+Date.now()),name,type,diameter,angle,tip,cutLength,shank:Number($('ncToolShankLib').value)||diameter,totalLength:Number($('ncToolTotalLib').value)||cutLength,cutProfiles:{...activeCutProfiles}};
    const idx=tools.findIndex(t=>t.id===item.id);if(idx>=0)tools[idx]=item;else tools.push(item);
    selectedTool=item.id;persist();renderTools();loadToolForm();
  });
  $('ncToolDelete').addEventListener('click',()=>{
    if(!selectedTool)return;
    const item=tools.find(t=>t.id===selectedTool);if(!item)return;
    if(item.id.startsWith('seed-')){alert('Las herramientas iniciales no se pueden borrar; puedes editarlas o crear una copia.');return;}
    tools=tools.filter(t=>t.id!==selectedTool);selectedTool=tools[0]?.id||null;persist();renderTools();loadToolForm();
  });
  $('ncToolApplyCam').addEventListener('click',()=>{
    const saved=tools.find(item=>item.id===selectedTool);if(!saved){alert('Selecciona o guarda una herramienta primero.');return;}
    captureMaterialParams();
    const tool={...saved,type:$('ncToolKind').value,diameter:Number($('ncToolDiameter').value),angle:Number($('ncToolAngleLib').value),tip:Number($('ncToolTipLib').value),cutLength:Number($('ncToolCutLib').value)};
    const profile=activeCutProfiles[selectedMaterial]||{};
    const result=window.LogoRasterApp?.applyCutProfile?.({tool,profile,toolName:tool.name,material:selectedMaterial,materialLabel:materials.find(item=>item.id===selectedMaterial)?.label});
    if(!result?.ok){alert(result?.message||'No se pudo aplicar la herramienta a CAM.');return;}
    close();
  });
  $('ncToolApply').addEventListener('click',()=>{
    const t=tools.find(item=>item.id===selectedTool);if(!t){alert('Selecciona o guarda una herramienta primero.');return;}
    $('ncToolType').value=t.type;$('ncToolD').value=t.diameter;$('ncToolA').value=t.angle;$('ncToolTip').value=t.tip;$('ncToolCut').value=t.cutLength;
    $('ncToolType').dispatchEvent(new Event('change',{bubbles:true}));close();
    if(window.toast)window.toast('Herramienta aplicada a la simulación NC. Comprueba que coincide con la herramienta física.');
  });
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('ncLibraryBackdrop').hidden)close();});
  window.LogoRasterNCLibrary={
    open,entries,
    tools:()=>tools.map(t=>({...t,cutProfiles:{...(t.cutProfiles||{})}})),
    getSelectedTool:()=>{const item=tools.find(t=>t.id===selectedTool);return item?{...item,cutProfiles:{...(item.cutProfiles||{})}}:null;},
    getSelectedToolId:()=>selectedTool,
    pushToolLibrary,pullToolLibrary
  };
  renderCodes();loadToolForm();renderExercise();
})();