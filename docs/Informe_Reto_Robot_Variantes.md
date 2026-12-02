# Informe del reto: Programas de robot para variantes de piezas

> Documento de traspaso para seguir desarrollando en la Mac.
> Resume todo lo revisado, pensado y decidido hasta el **2 de diciembre de 2026**.
> Fuente del reto: `Robotics_challenges/Challenge_1_Robot_programs_for_variants.docx` (texto original completo en el Anexo A).

---

## Índice

1. [Resumen ejecutivo](#1-resumen-ejecutivo)
2. [Contexto del hackathon](#2-contexto-del-hackathon)
3. [El reto, explicado](#3-el-reto-explicado)
4. [Por qué elegimos este reto](#4-por-qué-elegimos-este-reto)
5. [Decisiones tomadas](#5-decisiones-tomadas)
6. [Principios de diseño](#6-principios-de-diseño)
7. [Arquitectura y flujo completo](#7-arquitectura-y-flujo-completo)
8. [Detalle de cada componente](#8-detalle-de-cada-componente)
9. [Dónde se usa IA y dónde no](#9-dónde-se-usa-ia-y-dónde-no)
10. [Sub-agentes: cuáles y cómo](#10-sub-agentes-cuáles-y-cómo)
11. [Datos que tenemos que crear](#11-datos-que-tenemos-que-crear)
12. [Métricas para la demo](#12-métricas-para-la-demo)
13. [Stack técnico y hardware](#13-stack-técnico-y-hardware)
14. [Alcance: MVP y extras](#14-alcance-mvp-y-extras)
15. [Plan de trabajo hasta el hackathon](#15-plan-de-trabajo-hasta-el-hackathon)
16. [Guion de la demo](#16-guion-de-la-demo)
17. [Riesgos y mitigaciones](#17-riesgos-y-mitigaciones)
18. [Preguntas abiertas para los organizadores](#18-preguntas-abiertas-para-los-organizadores)
19. [Cómo continuar en la Mac](#19-cómo-continuar-en-la-mac)
20. [Anexo A: texto original del reto](#anexo-a-texto-original-del-reto)
21. [Anexo B: otros retos revisados](#anexo-b-otros-retos-revisados)

---

## 1. Resumen ejecutivo

**El reto.** Cuando llega una variante de una pieza (2 mm más larga, otro patrón de agujeros, otra bandeja), alguien tiene que modificar a mano el programa del robot y probarlo lento en la celda real. El reto pide **escribir la lógica** de qué parte del programa depende de la geometría de la pieza, cuál de la pinza, cuál del útil o la bandeja, y cuál es una costumbre de la casa. Con esa lógica, el sistema **propone el programa modificado y explica cada cambio**. Nada corre en un robot sin que un técnico lo libere.

**Nuestra solución (en una frase).** Una aplicación web donde el ingeniero sube la pieza original (STEP o STL), la IA la reconstruye como modelo paramétrico verificado y dibuja un plano, el usuario marca a mano alzada qué cotas cambian, se genera la pieza nueva y, con un motor de reglas, se recalcula el programa del robot y se simula en 3D con detección de colisiones antes de pedir la aprobación del técnico.

**Lo que nos diferencia:**
- Reglas **deterministas** que calculan cada coordenada, con una explicación por cambio.
- **IA que aprende** las costumbres de la casa a partir de programas antiguos y **se verifica sola** (no "un LLM que adivina números").
- **Simulación 3D con colisiones** en tiempo real en la web, con pruebas masivas de cientos de variantes.
- **Dos confirmaciones humanas**: una para la pieza y otra para el programa.

**Fecha clave.** El hackathon es el **lunes 7 de diciembre de 2026**. Quedan 4 días de preparación (jueves 3 a domingo 6).

---

## 2. Contexto del hackathon

- La carpeta `Hackathon_7.12` tiene 12 categorías con más de 30 retos. Revisamos 9 categorías antes de elegir (ver Anexo B). Faltaban por revisar: `Coding_guidelines`, `github`, `Neo4j_enablement` y `Semvec_productification`.
- **Regla confirmada por el usuario:** el día del hackathon **no darán datos** (datasets, JSON, logs, CSV, correos…) más allá de los documentos, salvo que un reto diga lo contrario. **Hay que crear o conseguir los datos nosotros.** Nuestro reto no promete datos.
- **Patrocinadores que aparecen en muchos retos:** **Semvec** (capa de memoria para agentes, de Versino PsiOmega) y **Neo4j** (base de datos de grafos). Usarlos donde aporte puede sumar puntos, pero nunca a la fuerza.
- **Duración del día del evento:** no está claro. Un documento habla de "12 horas de hackathon" y otro de "un día de unas 7,5 horas". Hay que confirmarlo.
- **Showroom virtual:** el reto `Digital_Twin_Community/Showroom_solutions` propone que **todos** los prototipos sean "showroom-ready": un archivo `showroom.yaml` (problema, público, valor, 3–5 pasos de demo, límites, estado), marcas `data-tour="..."` en los botones clave de la interfaz, un modo demo con datos de ejemplo y documentación simple. Es probable que lo pidan a todos los equipos, así que conviene prepararlo (ver sección 14).

---

## 3. El reto, explicado

### 3.1 Qué es un programa de robot
Una lista de posiciones y acciones: ir a un punto seguro, acercarse a la bandeja, abrir la pinza, bajar, cerrar, subir, ir al útil, colocar, soltar y retirarse. Las posiciones son coordenadas, normalmente **relativas** a un sistema de referencia: la bandeja, el útil o la pieza.

### 3.2 El caso de las variantes
Ejemplo del documento: la carcasa pasa de **80 mm a 92 mm** de alto.
- **No cambia:** la secuencia, los puntos seguros, las señales.
- **Cambia:** la altura de agarre, la altura de aproximación sobre la bandeja, la posición de colocación en el útil y, quizá, el patrón de la bandeja.

Un programador lo hace en minutos, lo prueba a velocidad reducida y lo repite con la siguiente variante. Solo unas pocas personas saben hacerlo, así que las celdas esperan.

### 3.3 Lo que falta no es una herramienta: es la lógica
Para cada elemento del programa hay que saber **de qué depende**:

| Categoría | Ejemplo |
|---|---|
| Geometría de la pieza | Altura de agarre = alto de la pieza − 15 mm |
| Pinza | Largo de los dedos, apertura |
| Útil y bandeja | La posición de colocación depende del útil, **no** de la pieza |
| Costumbre de la casa | "Siempre 20 mm extra en cada aproximación": se **aprende** de programas existentes, no se razona |
| Fijo | Puntos seguros, señales, secuencia |

Escrito como reglas, esto permite **proponer un programa cambiado y explicar cada cambio**.

### 3.4 La solución ingenua que el reto rechaza
Un LLM al que le piden "adapta el programa" cambiará números que parecen relacionados y dejará otros igual. No sabrá que la posición de colocación depende del útil y no de la pieza, y no dirá por qué cambió lo que cambió. **En robótica, un programa que parece correcto pero está mal es el más peligroso.**

### 3.5 Formato neutral
Los fabricantes usan lenguajes propios (KRL, RAPID…). **Basta un formato de texto simple, definido por el equipo**, para mostrar la lógica. **No se necesitan robot, licencia de simulador ni software del fabricante.**

### 3.6 Línea de seguridad
- Nada corre en un robot sin revisión.
- Cada cambio propuesto lleva su razón.
- Cada posición propuesta se comprueba contra el **área de trabajo permitida** y el **alcance del robot** antes de que la vea una persona.
- Un técnico lo libera.

### 3.7 Roles afectados
Programadores de robots, jefes de producción y de turno, ingeniería de diseño (si el cambio viene en datos legibles por máquina, la diferencia se puede calcular), seguridad y calidad (un punto mal puesto no da error: mete el robot en el útil), e integradores (reciben estos pedidos de muchos clientes).

### 3.8 Beneficios que menciona el reto
Las variantes dejan de esperar a una persona (minutos en vez de cola), lotes más pequeños rentables, conocimiento capturado como reglas propias de la empresa, consistencia entre celdas y plantas, y **menos pruebas lentas en la celda real**.

### 3.9 Criterios de evaluación
**El documento no trae criterios explícitos.** Los inferimos del texto:
1. ¿El programa propuesto es correcto para la variante?
2. ¿**Cada cambio está explicado** y ligado a una regla?
3. ¿Se comprueban alcance y área de trabajo **antes** de que lo vea una persona?
4. ¿Se capturan las **costumbres de la casa** a partir de programas existentes?
5. ¿Queda claro que un humano libera?
6. ¿Funciona sin robot ni software propietario?
7. ¿Se ve el valor de negocio (minutos en vez de días, menos pruebas en la celda)?

---

## 4. Por qué elegimos este reto

- **Poca competencia probable:** es un reto de nicho industrial; la mayoría de equipos irá a retos de IA "genéricos".
- **Demo muy visual:** la pieza cambia, el robot se mueve en 3D y las colisiones se ven en rojo.
- **No necesita hardware ni licencias**, y todos los datos se pueden generar.
- **Diferenciador claro con IA bien usada:** aprender reglas y verificarse, frente a la "solución ingenua" que el propio reto critica.
- **El usuario tiene una Mac M5 con 24 GB**, ideal para simulación con MuJoCo.

**Alternativas fuertes que se consideraron** (por si hubiera que cambiar): Red Flag Hunt (Fintech, puntaje objetivo y kit incluido), concepto de celda robótica desde una consulta (Robotics 2, el más "fácil" de la categoría), paradas de celda (Robotics 3), Chief of Staff para una atleta (Sports) y sincronización Doctolib → PMS (Medtech, bloqueado por cuentas de prueba). Ver Anexo B.

---

## 5. Decisiones tomadas

| Tema | Decisión |
|---|---|
| Reto | Robotics Challenge 1: programas de robot para variantes |
| Entrada de la pieza | **STEP** (preferida, geometría exacta y con unidades) y **STL** (respaldo; sin unidades, hay que confirmarlas) |
| Primer paso | **Medición determinista** de la pieza, sin IA |
| CAD | **CadQuery** (Python, paramétrico, exporta STEP y STL). **Se descarta Blender / Blender MCP** como herramienta principal: trabaja con mallas, no con cotas, y no exporta STEP de forma nativa |
| Reconstrucción | La IA escribe el modelo CadQuery y **se autoverifica** contra el original; corre como **sub-agente** |
| Plano | Generado automáticamente, con cotas **ligadas a parámetros** del modelo |
| Edición | El usuario marca a mano alzada las cotas que cambian; valor nuevo tecleado o manuscrito |
| Confirmaciones | Dos: la pieza (con el plano) y el programa (con la simulación) |
| Simulación | **MuJoCo**, cinemática + colisiones (sin física de fuerzas) |
| Visor | Web en tiempo real (**viser** recomendado; three.js como alternativa) |
| ROS | **No se usa.** Solo los modelos de robot (MJCF/URDF) |
| Desarrollo | En la **Mac M5** |

---

## 6. Principios de diseño

1. **Las reglas calculan; la IA no decide números.** Toda coordenada del programa sale de una regla determinista y repetible.
2. **La IA aprende y explica.** Descubre costumbres de la casa en programas antiguos, reconstruye piezas, lee anotaciones manuscritas y explica cambios en lenguaje natural.
3. **Todo lo que propone la IA se verifica con código:** desviación geométrica de la reconstrucción, hipótesis de reglas contra el historial, alcance y colisiones del programa.
4. **Cada cambio lleva su razón**, con la regla que lo produjo.
5. **El humano libera**, dos veces.
6. **Límites honestos:** familia de piezas prismáticas; lo demás queda fuera y se dice en el README.
7. **Flujo fijo donde se pueda, agente solo donde haga falta.** Más fiable en una demo en vivo.

---

## 7. Arquitectura y flujo completo

```
┌──────────────────────────── Interfaz web (navegador) ────────────────────────────┐
│  1. Subir STEP/STL   4. Plano interactivo   5. Marcar a mano alzada               │
│  6. Plano nuevo + 3D "fantasma" + ✅ confirmar pieza                               │
│  8. Simulación 3D en tiempo real + semáforo   9. ✅ técnico libera el programa     │
└───────────────▲───────────────────────────────────────────────▲──────────────────┘
                │ WebSocket / HTTP                              │
┌───────────────┴──────────────── Backend Python (Mac) ─────────┴──────────────────┐
│  2. Medición determinista (OCP/CadQuery para STEP, trimesh para STL)              │
│  3. Sub-agente de reconstrucción  ──►  modelo CadQuery paramétrico verificado     │
│  4. Generador de plano (vistas + cotas ligadas a parámetros, SVG)                 │
│  5. Selección por trazo (hit-test) + lectura de valor manuscrito (visión)         │
│  6. Regeneración CadQuery + chequeos geométricos  ──►  STEP + STL                 │
│  7. Extracción de parámetros para el robot  ──►  motor de reglas  ──►  programa   │
│     (las reglas vienen de: geometría, pinza, útil + costumbres descubiertas por   │
│      el sub-agente de descubrimiento de reglas)                                   │
│  8. IK + trayecto + MuJoCo (alcance, área de trabajo, colisiones, holguras)       │
└──────────────────────────────────────────────────────────────────────────────────┘
```

### Pasos en orden
1. **Subir** la pieza original (STEP o STL). Si es STL, confirmar unidades.
2. **Medición determinista:** lista de rasgos con valores y confianza.
3. **Reconstrucción paramétrica** por el sub-agente, con autoverificación (desviación máxima contra el original).
4. **Plano automático:** vistas con cotas, cada una ligada a un parámetro.
5. **Edición a mano alzada:** el trazo selecciona cotas; el valor nuevo se teclea o se escribe a mano.
6. **Regeneración:** pieza nueva, plano nuevo con cambios resaltados (80 → 92), pieza vieja como "fantasma" en 3D y chequeos automáticos. ✅ **Primera confirmación** (la pieza).
7. **Exportar STEP + STL**, extraer los parámetros que le importan al robot y aplicar el **motor de reglas** para obtener el programa nuevo, con cada cambio explicado.
8. **Simulación:** alcance, área de trabajo, colisiones y holguras, con semáforo.
9. ✅ **Segunda confirmación:** el técnico libera el programa.

---

## 8. Detalle de cada componente

### 8.1 Entrada y medición determinista

**STEP (preferido).** CadQuery/OCP lee las caras del sólido y su tipo (plano, cilindro…), con radios y posiciones exactos y con unidades.

**STL (respaldo).** Con `trimesh`:
- caja envolvente y dimensiones generales;
- grupos de caras coplanares (caras planas grandes = superficies de apoyo y de agarre);
- **cortes** de la malla con planos paralelos: los contornos cerrados que salen se ajustan a círculos para detectar **agujeros** (diámetro y posición);
- redondeo a valores plausibles (por ejemplo a 0,1 mm) y **nivel de confianza** por rasgo.

**Cuidado con el STL:** no tiene unidades (asumir mm y preguntar), las curvas están facetadas (los diámetros son aproximados) y no hay rasgos como tales.

**Familia de piezas soportada (alcance):** piezas prismáticas, como carcasas, placas, bloques con agujeros, bolsillos, cilindros y ejes simples. Piezas orgánicas o fundidas: fuera de alcance, declarado.

**Salida:** un JSON de rasgos, por ejemplo:
```json
{
  "unidades": "mm",
  "caja": {"largo": 100.0, "ancho": 60.0, "alto": 80.0},
  "agujeros": [
    {"centro": [-25.0, 0.0], "diametro": 6.0, "profundidad": "pasante", "confianza": 0.97},
    {"centro": [25.0, 0.0], "diametro": 6.0, "profundidad": "pasante", "confianza": 0.97}
  ],
  "caras_planas": ["superior", "inferior", "laterales x4"]
}
```

### 8.2 Reconstrucción paramétrica (sub-agente)
La IA recibe los rasgos medidos y escribe un modelo **CadQuery con parámetros con nombre** (alto, ancho, largo, agujeros…). Después:
1. se genera el sólido;
2. se compara con el original midiendo la **distancia entre superficies** (puntos muestreados del modelo nuevo frente a la malla original);
3. si la desviación supera la tolerancia (por ejemplo 0,1 mm), la IA corrige el código;
4. se repite hasta cumplirla o hasta un número máximo de intentos.

**Resultado:** "pieza reconstruida, desviación máxima 0,04 mm", con el código CadQuery y la lista de parámetros. Ver sección 10.

**Plan B:** si la reconstrucción falla, el usuario elige una **plantilla paramétrica** (caja con agujeros, placa, eje) y la ajusta.

### 8.3 Plano interactivo
- Vistas ortogonales (frontal, superior, lateral) y una isométrica, a partir del modelo CadQuery (CadQuery exporta proyecciones a SVG).
- **Las cotas las dibujamos nosotros** como elementos SVG, cada uno con el `id` de su parámetro. Así cada cota es "viva": seleccionarla es seleccionar el parámetro.
- **El plano no es de fabricación:** solo las cotas que le importan al robot (alto, ancho, largo, posición de agujeros si hay pines de centrado, zonas de agarre).

### 8.4 Edición a mano alzada
- Una capa de dibujo sobre el SVG captura los trazos del puntero o el lápiz.
- **Selección (sin IA):** el trazo se convierte en polígono y se calcula con qué cotas se cruza (hit-test geométrico).
- **Valor nuevo:**
  - tecleado (siempre disponible);
  - o escrito a mano: se envía la imagen del trazo a Claude con visión, que lo lee ("92") y **pide confirmación**.
- **Niveles de dificultad:**
  - seleccionar cotas: ✅ fácil y robusto;
  - escribir el valor a mano: ✅ viable con confirmación;
  - dibujar geometría nueva (un agujero nuevo): ⚠️ difícil, solo como extra.

### 8.5 Regeneración, chequeos y primera confirmación
- Se actualizan los parámetros y CadQuery regenera el sólido.
- **Chequeos automáticos:** paredes mínimas, agujeros dentro de la pieza, el sólido es válido y **solo cambió lo pedido** (comparación de geometría entre vieja y nueva fuera de las zonas editadas).
- Se muestra el plano nuevo con los cambios resaltados (80 → 92 mm) y la pieza vieja como "fantasma" en 3D.
- ✅ El usuario confirma. Se exportan **STEP y STL**.

### 8.6 Parámetros para el robot
De la pieza nueva se extrae lo que usan las reglas: alto, huella (largo × ancho), caras de agarre, centro de masa aproximado, posición de agujeros si el útil usa pines, y holgura disponible en la bandeja.

### 8.7 Formato del programa (definido por nosotros)
JSON simple con marcos de referencia, pasos y acciones:
```json
{
  "programa": "carcasa_80",
  "pieza": "carcasa_80",
  "celda": "celda_A",
  "marcos": {
    "bandeja": {"origen": [400, -200, 0], "rotacion_z": 0},
    "util":    {"origen": [450,  250, 50], "rotacion_z": 90}
  },
  "pasos": [
    {"id": "P1", "accion": "mover",         "tipo": "seguro",       "marco": "base",    "pos": [300, 0, 400]},
    {"id": "P2", "accion": "mover",         "tipo": "aproximacion", "marco": "bandeja", "pos": [0, 0, 120]},
    {"id": "P3", "accion": "abrir_pinza"},
    {"id": "P4", "accion": "mover_lineal",  "tipo": "agarre",       "marco": "bandeja", "pos": [0, 0, 65], "velocidad": 0.1},
    {"id": "P5", "accion": "cerrar_pinza"},
    {"id": "P6", "accion": "mover_lineal",  "tipo": "retirada",     "marco": "bandeja", "pos": [0, 0, 120]},
    {"id": "P7", "accion": "mover",         "tipo": "aproximacion", "marco": "util",    "pos": [0, 0, 130]},
    {"id": "P8", "accion": "mover_lineal",  "tipo": "colocacion",   "marco": "util",    "pos": [0, 0, 82], "velocidad": 0.1},
    {"id": "P9", "accion": "abrir_pinza"},
    {"id": "P10","accion": "mover_lineal",  "tipo": "retirada",     "marco": "util",    "pos": [0, 0, 130]},
    {"id": "P11","accion": "mover",         "tipo": "seguro",       "marco": "base",    "pos": [300, 0, 400]}
  ]
}
```
(Los valores son ilustrativos.)

### 8.8 Motor de reglas
Cada regla dice **qué campo afecta, de qué depende, la fórmula, su origen y su confianza**:
```json
{"id": "R3", "aplica_a": "tipo=agarre, eje z", "depende_de": ["pieza.alto"],
 "formula": "pieza.alto - 15", "origen": "geometria", "confianza": 1.0}
{"id": "R7", "aplica_a": "tipo=aproximacion, eje z", "depende_de": ["pieza.alto"],
 "formula": "pieza.alto + 20", "origen": "costumbre_descubierta", "confianza": 0.94,
 "evidencia": "47 de 50 programas; 3 excepciones marcadas"}
{"id": "R9", "aplica_a": "tipo=colocacion, eje z", "depende_de": ["util.fondo_bolsillo", "pieza.alto"],
 "formula": "util.fondo_bolsillo + pieza.alto - 10", "origen": "util", "confianza": 1.0}
```
**Salida por cada cambio:**
> `P4.z: 65 → 77 mm` · **R3** (geometría): altura de agarre = alto de la pieza − 15 mm.
> `P2.z: 100 → 112 mm` · **R7** (costumbre de la casa, 94 %): aproximación = alto + 20 mm.

Lo que no cambia también se muestra ("P1, P11: puntos seguros, fijos").

### 8.9 Descubrimiento de costumbres de la casa (sub-agente)
Con el **historial de programas** (pares versión vieja → versión nueva):
1. La IA propone hipótesis: "la aproximación parece ser siempre alto + 20 mm".
2. **El código las verifica** contra todos los programas: se cumple en 47 de 50.
3. La regla queda con su confianza y las excepciones van a revisión humana.
4. Si se quiere, la simulación muestra **por qué** existe la costumbre (con 10 mm, la pieza más alta rozaría la bandeja).

### 8.10 Verificación: alcance, área de trabajo y colisiones
- **Cinemática inversa (IK):** convierte cada pose deseada en ángulos de articulación (librería **mink**, sobre MuJoCo). Si no hay solución, el robot **no llega**.
- **Área de trabajo permitida:** caja o volumen definido por celda; cualquier punto fuera se rechaza.
- **Trayecto:** interpolación en pasos pequeños entre puntos, para detectar choques **en el camino** y no solo en los puntos.
- **La pieza viaja con la pinza** durante el transporte.
- **Colisiones con MuJoCo, solo cinemática** (sin física):
  ```python
  for t, q in enumerate(trayectoria):
      data.qpos[:6] = q
      mujoco.mj_forward(model, data)           # solo geometría
      for i in range(data.ncon):
          c = data.contact[i]
          if (c.geom1, c.geom2) not in contactos_esperados:   # ej. pinza-pieza al agarrar
              alertas.append((t, c.geom1, c.geom2, c.dist))
  ```
- **Holguras:** dar a cada objeto un "margen" igual a la holgura de seguridad (por ejemplo 5 mm). Así MuJoCo avisa cuando algo pasa **demasiado cerca**.
- **Semáforo:** 🔴 choca o no llega · 🟡 pasa a menos de la holgura · 🟢 bien.
- **Qué atrapa la simulación que el alcance solo no ve:** la pieza más alta chocando con el borde del útil, los dedos golpeando la pared de la bandeja, un trayecto que cruza un obstáculo aunque los puntos estén bien, y giros bruscos de muñeca.

### 8.11 Simulación y visor web en tiempo real
- **MuJoCo** con un robot de **MuJoCo Menagerie** (por ejemplo `universal_robots_ur5e`) y una pinza (`robotiq_2f85`), más bandeja, útil, mesa y vallas como cajas simples, y la pieza como malla STL desde CadQuery.
- **Visor:** **viser** (librería de Python que sirve un visor 3D en el navegador, con deslizadores y botones). En cada fotograma, Python lee de MuJoCo la posición de cada geometría y se la pasa al visor: **un solo modelo**, nunca se desincronizan.
- Al navegador viaja muy poco (posiciones + alertas), así que va fluido a 30–60 fotogramas por segundo, incluso con varios escenarios a la vez.
- **Alternativa:** three.js propio (más control visual, más trabajo).
- **En la Mac:** para la ventana nativa del visor de MuJoCo hay que lanzar los scripts con `mjpython` en vez de `python`.

### 8.12 Pruebas masivas
Se generan cientos de variantes sintéticas (alturas de 60 a 120 mm, otras bandejas), se aplican las reglas y se simula todo en paralelo. Resultado del tipo: "500 variantes: 471 🟢, 21 🟡, 8 🔴 → enviadas a revisión humana". La comprobación cinemática tarda milisegundos por programa.

### 8.13 Comparación con la solución ingenua
Para la demo: pedirle a un LLM que "adapte el programa" sin reglas, simularlo y mostrar que **choca**, frente a nuestro programa que pasa limpio con cada cambio explicado. Es exactamente lo que el reto advierte, y lo convierte en un argumento visible.

---

## 9. Dónde se usa IA y dónde no

| Parte | ¿IA? | Por qué |
|---|---|---|
| Medir la pieza (STEP/STL) | **No** | Medición geométrica exacta y repetible |
| Reconstruir el modelo paramétrico | **Sí** (sub-agente) | Interpretar la intención de diseño y escribir CadQuery; se verifica con la desviación |
| Generar el plano | No | Proyección + cotas desde los parámetros |
| Seleccionar cotas con el trazo | No | Hit-test geométrico |
| Leer el valor escrito a mano | **Sí** (visión) | Con confirmación del usuario |
| Regenerar la pieza y chequearla | No | CadQuery + reglas geométricas |
| Calcular las coordenadas nuevas | **No** | Debe ser una cuenta exacta |
| Comprobar alcance, área y colisiones | **No** | Cinemática y geometría |
| Descubrir costumbres de la casa | **Sí** (sub-agente) | Proponer hipótesis; el código las verifica |
| Explicar cada cambio en lenguaje natural | **Sí** | Para que el técnico apruebe rápido |
| Interpretar una variante descrita en texto | Sí, opcional | Texto → parámetros, con confirmación |

**Resumen:** la IA aprende y explica, las reglas calculan y la cinemática verifica.

---

## 10. Sub-agentes: cuáles y cómo

**Respuesta corta:** sí, la reconstrucción encaja muy bien como sub-agente: tiene una tarea acotada, sus propias herramientas, un **criterio de terminación verificable** (desviación < tolerancia) y genera mucho contexto intermedio (intentos de código, mediciones) que no debe ensuciar el resto del sistema.

### 10.1 Qué es agente y qué no
| Pieza | Tipo |
|---|---|
| Orquestación general (pasos 1–9) | **Flujo fijo en código** (más fiable en vivo) |
| Medición determinista | Herramienta (función Python) |
| **Reconstrucción paramétrica** | **Sub-agente A** |
| **Descubrimiento de costumbres de la casa** | **Sub-agente B** |
| Lectura de valor manuscrito | Una sola llamada a Claude con imagen (no agente) |
| Explicación de cambios | Una sola llamada por programa (no agente) |
| Motor de reglas, IK, simulación | Código determinista |

### 10.2 Sub-agente A: reconstrucción
- **Entrada:** archivo de la pieza + JSON de rasgos medidos + tolerancia.
- **Herramientas:**
  - `medir_malla` / `medir_step`: rasgos y confianza;
  - `ejecutar_cadquery`: ejecuta el código propuesto y devuelve errores o el sólido;
  - `comparar_con_original`: desviación máxima y media, y zonas con más error;
  - `renderizar_vistas` (opcional): imágenes del original y del modelo, para que la IA compare visualmente.
- **Terminación:** desviación máxima < tolerancia, o N intentos (por ejemplo 6) → si no, plan B con plantilla.
- **Salida estructurada:** código CadQuery, lista de parámetros con nombre y valor, desviación lograda e intentos.
- **Seguridad:** el código CadQuery se ejecuta en un proceso aparte con tiempo límite.

### 10.3 Sub-agente B: descubrimiento de reglas
- **Entrada:** historial de programas (pares viejo → nuevo) y parámetros de cada pieza.
- **Herramientas:**
  - `listar_programas`, `leer_programa`;
  - `probar_hipotesis(formula, campo)`: devuelve en cuántos programas se cumple y las excepciones;
  - `guardar_regla`: con origen, confianza y evidencia.
- **Terminación:** todos los campos que cambian quedan cubiertos por una regla verificada o marcados como "sin regla → humano".
- **Salida:** catálogo de reglas con evidencia. Lo revisa una persona antes de usarlo.

### 10.4 Implementación
- **Claude vía Messages API**, con el SDK oficial de Python (`anthropic`) y el **Tool Runner** (herramientas definidas con `@beta_tool` y ejecutadas con `client.beta.messages.tool_runner(...)`). El bucle corre **en la Mac**, porque las herramientas (CadQuery, trimesh, MuJoCo) son locales.
- **Modelo:** `claude-opus-5-5` (también lee imágenes, útil para la escritura a mano y para comparar vistas).
- Cada sub-agente tiene su propio prompt de sistema y su propio juego de herramientas; el flujo principal lo llama y recibe solo el resultado final.
- **Alternativa:** Managed Agents (Anthropic hospeda el bucle). No lo recomendamos aquí porque las herramientas y la demo son locales; queda como opción futura.
- **Antes de escribir el código del agente**, consultar la documentación actual del SDK de Anthropic para Python (la API cambia con frecuencia).

---

## 11. Datos que tenemos que crear

El reto no trae datos y los organizadores no darán nada. Creamos una **"fábrica sintética"** donde **nosotros conocemos la verdad**, para poder medir.

| Dato | Cómo |
|---|---|
| **Piezas** | 3–4 familias paramétricas en CadQuery (carcasa, placa con agujeros, bloque con bolsillo, eje), exportadas a STEP y STL. Algunas variantes para la demo |
| **Celda** | Un robot (UR5e de Menagerie), una pinza, una bandeja en cuadrícula, un útil con bolsillo, una mesa y vallas |
| **Costumbres de la casa (ocultas)** | Ejemplos: aproximación = alto + 20 mm, retirada de 50 mm, agarre al 60 % del alto, último tramo a velocidad lenta, colocación desde 30 mm por encima |
| **Historial de programas** | Un generador escribe 30–50 programas de variantes siguiendo esas costumbres, con **algo de ruido y algunas excepciones** para imitar a programadores reales |
| **Variantes de prueba** | Cientos generadas automáticamente para las pruebas masivas |
| **Respuesta correcta** | Para cada variante se sabe el programa correcto, así que se mide si el sistema acierta |

Las costumbres se **esconden** al sub-agente B: el reto pide que las descubra.

---

## 12. Métricas para la demo

| Métrica | Ejemplo de resultado |
|---|---|
| Desviación de la reconstrucción | "máx. 0,04 mm" |
| Puntos del programa derivados correctamente | "112 de 112 frente a la respuesta correcta" |
| Costumbres descubiertas | "4 de 5 reglas ocultas encontradas, 0 falsas" |
| Pruebas masivas | "500 variantes: 471 🟢 · 21 🟡 · 8 🔴" |
| Solución ingenua frente a la nuestra | "LLM solo: 3 colisiones en 10 variantes · reglas: 0" |
| Tiempo por variante | "segundos, frente a minutos u horas a mano" |
| Cobertura de explicaciones | "100 % de los cambios con regla asociada" |

(Los números son ilustrativos; se reemplazan por los reales.)

---

## 13. Stack técnico y hardware

### Hardware
- **Mac con Apple M5 y 24 GB:** máquina principal de desarrollo. Sobra para todo: la comprobación cinemática es muy liviana y la animación la dibuja el navegador.
- Laptop Windows (RTX 4060 Laptop, Ryzen 7 7840HS, 16 GB): no es necesaria para este reto. El código es multiplataforma.

### Software
| Herramienta | Uso | Nota en Mac |
|---|---|---|
| Python 3.11 o 3.12 | Todo el backend | CadQuery/OCP suele ir por detrás con versiones muy nuevas de Python |
| **CadQuery** (+ OCP) | Piezas paramétricas, lectura de STEP, exportación STEP/STL, proyecciones SVG | `pip`; si falla, instalar con conda (`conda-forge`) |
| **trimesh** | Medición de STL, cortes, distancias entre superficies | `pip` |
| **MuJoCo** | Simulación cinemática y colisiones | Soporte nativo para Apple Silicon; usar `mjpython` para el visor nativo |
| **MuJoCo Menagerie** | Modelos de robot y pinza listos (UR5e, Robotiq 2F-85…) | `git clone` del repositorio de Google DeepMind |
| **mink** | Cinemática inversa sobre MuJoCo | `pip` |
| **viser** | Visor 3D web en tiempo real desde Python | `pip` |
| **anthropic** (SDK) | Sub-agentes y llamadas a Claude | Necesita `ANTHROPIC_API_KEY` o `ant auth login` |
| FastAPI (opcional) | API para la interfaz de subida y el plano | `pip` |
| **ROS** | **No se usa** | En macOS es soporte de nivel 3 desde ROS 2 Humble (sin binarios oficiales) |
| Blender / Blender MCP | **Descartado** como camino principal | Opcional solo para renders bonitos |

---

## 14. Alcance: MVP y extras

### MVP (lo que tiene que funcionar sí o sí)
1. Subir **STEP** de una pieza prismática → medición → modelo paramétrico (reconstrucción o plantilla).
2. Plano con cotas clicables y edición de valor (tecleado).
3. Regeneración + confirmación de la pieza.
4. **Motor de reglas** con reglas de geometría, pinza y útil + explicación por cambio.
5. IK + alcance + área de trabajo + **colisiones** en MuJoCo.
6. Visor web con el robot animado, la pieza nueva y el semáforo.
7. Confirmación del técnico.
8. README con enfoque, datos y límites.

### Extras (por orden de valor)
1. **Sub-agente B**: descubrimiento de costumbres de la casa con evidencia.
2. **Pruebas masivas** con resumen.
3. **Comparación con la solución ingenua** (LLM solo choca).
4. Entrada **STL** con autoverificación de la reconstrucción.
5. Selección **a mano alzada** + valor **manuscrito** leído con visión.
6. Deslizador en vivo ("alto de la pieza") que recalcula y anima al instante.
7. Cuadrícula de 9–16 escenarios animándose a la vez.
8. `showroom.yaml` + `data-tour` + modo demo (por si el showroom lo exige).
9. Memoria de decisiones del técnico (Semvec) — solo si aporta.

### Fuera de alcance (declarado)
Piezas orgánicas o fundidas, dibujar geometría nueva a mano, lenguajes propietarios de robot, robots reales.

---

## 15. Plan de trabajo hasta el hackathon

**Pregunta abierta crítica:** ¿se permite llegar con código ya escrito? (Un documento de otro reto habla de "2 semanas de preparación", lo que sugiere que sí.) Si no se permite, usar estos días para prototipos, decisiones y práctica, y reescribir rápido el día del evento.

**Reparto sugerido del esfuerzo:** ~30 % pieza y plano · ~50 % reglas y simulación · ~20 % interfaz y demo.

| Día | Frente A: pieza y plano | Frente B: reglas y datos | Frente C: simulación y visor |
|---|---|---|---|
| **Jue 3** | Familias de piezas en CadQuery; medición de STEP | Formato del programa; "fábrica sintética" con costumbres ocultas; generador de historial | Celda en MuJoCo (UR5e + pinza + bandeja + útil); cargar pieza STL |
| **Vie 4** | Medición de STL; sub-agente A (reconstrucción + desviación) | Motor de reglas + explicaciones | IK con mink, trayecto, pieza pegada a la pinza, colisiones y holguras |
| **Sáb 5** | Plano SVG con cotas ligadas; edición y regeneración; chequeos | Sub-agente B (descubrimiento) | Visor viser; semáforo; pruebas masivas |
| **Dom 6** | Integración de todo el flujo de punta a punta · solución ingenua para comparar · guion y ensayo de la demo · README · plan B | | |
| **Lun 7** | Hackathon: pulir, extras (mano alzada, deslizador), ensayar y presentar | | |

Si el equipo es de 1–2 personas, priorizar en este orden: C (simulación) → B (reglas) → A con STEP y plantillas → resto.

---

## 16. Guion de la demo

1. **El problema (20 s):** "Cada variante obliga a reprogramar el robot a mano; la celda espera."
2. **Subir la pieza:** el ingeniero sube la carcasa vieja (STEP). La IA la reconstruye: "desviación máxima 0,04 mm". Aparece el plano.
3. **Marcar el cambio:** tacha "80" y escribe "92". La IA lee "92" y pide confirmación. Plano nuevo con el cambio resaltado y la pieza vieja como fantasma. ✅
4. **Programa nuevo:** lista de cambios, cada uno con su regla ("P4.z 65 → 77 · R3 geometría"; "P2.z 100 → 112 · R7 costumbre de la casa, 94 %, aprendida de 47 programas").
5. **Simulación:** el robot ejecuta el programa en 3D; todo 🟢.
6. **El contraste:** el mismo cambio hecho por un LLM sin reglas → 🔴 choca con el útil.
7. **Escala:** "500 variantes en segundos: 8 enviadas a revisión humana".
8. **Cierre:** el técnico aprueba. "De horas en cola a segundos, con cada cambio explicado y verificado."

Duración objetivo: 2–3 minutos. Tener un video grabado como respaldo por si algo falla en vivo.

---

## 17. Riesgos y mitigaciones

| Riesgo | Mitigación |
|---|---|
| La parte de CAD se come el tiempo | Limitar a piezas prismáticas; STEP primero; plantillas como plan B |
| La reconstrucción falla en vivo | Piezas de demo probadas de antemano; plantillas paramétricas |
| STL sin unidades o con mala calidad | Pedir confirmación de unidades; preferir STEP |
| Instalar CadQuery en la Mac da problemas | Usar Python 3.11/3.12; si `pip` falla, conda (`conda-forge`) |
| IK sin solución o posturas raras | Postura inicial de referencia; límites de articulaciones; avisar en vez de forzar |
| Falsos positivos de colisión (contactos esperados) | Lista explícita de contactos esperados por paso (agarre, colocación) |
| El jurado no ve "IA" | Mostrar el descubrimiento de reglas y la autoverificación como parte central |
| El jurado ve "demasiada IA" | Repetir el mensaje: la IA aprende y explica, las reglas calculan, la simulación verifica |
| Falla la conexión a la API de Claude en la demo | Resultados de los sub-agentes guardados en caché para las piezas de demo |
| No se permite código previo | Usar los días para prototipos y práctica; tener un plan de reconstrucción rápida |

---

## 18. Preguntas abiertas para los organizadores

1. ¿Se puede llegar con código y datos preparados?
2. ¿Cuánto dura el día y cuánto dura la presentación?
3. ¿Cuáles son los criterios de evaluación de este reto? ¿Quién lo propone y estará en el jurado?
4. ¿Hay claves de API de LLM para los equipos o cada uno trae la suya?
5. ¿Es obligatorio el formato "showroom-ready" (`showroom.yaml`, `data-tour`, modo demo)?
6. ¿Se espera usar las tecnologías de los patrocinadores (Semvec, Neo4j)?
7. ¿El problema owner puede darnos un ejemplo real (aunque anonimizado) de programa o de costumbres de la casa?

---

## 19. Cómo continuar en la Mac

### 19.1 Qué copiar
- **Toda la carpeta `Hackathon_7.12`** (incluye los documentos de los retos y este informe).
- **Importante:** la memoria de Claude Code de esta sesión vive en la laptop Windows y **no viaja a la Mac**. Este informe es el traspaso: todo lo necesario está aquí.

### 19.2 Preparar el proyecto
1. Crear una carpeta de proyecto (por ejemplo `robot-variantes/`) e iniciar git.
2. Copiar este informe dentro, por ejemplo como `docs/informe.md`.
3. Crear un `CLAUDE.md` en la raíz con una línea que apunte al informe ("Lee `docs/informe.md` antes de trabajar") y las decisiones clave de la sección 5.
4. Instalar el entorno (ejemplo con `uv`; ajustar si se usa conda):
   ```bash
   brew install uv
   uv venv --python 3.12
   source .venv/bin/activate
   uv pip install cadquery trimesh mujoco mink viser anthropic fastapi
   git clone https://github.com/google-deepmind/mujoco_menagerie
   ```
5. Configurar la clave de Anthropic (`ANTHROPIC_API_KEY`) o iniciar sesión con `ant auth login`.

### 19.3 Primer mensaje sugerido para Claude en la Mac
> "Lee `docs/informe.md`. Vamos a construir el MVP de la sección 14 siguiendo el plan de la sección 15. Empieza por el frente C: arma la celda en MuJoCo con el UR5e y la pinza Robotiq de Menagerie, una bandeja y un útil como cajas, y carga una pieza STL generada con CadQuery. Luego la comprobación de colisiones con holgura y un visor con viser."

---

## Anexo A: texto original del reto

> Archivo: `Robotics_challenges/Challenge_1_Robot_programs_for_variants.docx` (en inglés, sin fecha en el documento; los retos de la misma serie están fechados el 19/11/2026).

**Challenge 1: Robot programs for part variants**

A robot cell handles a part for years with one program. Then a variant arrives: two millimetres longer, a different hole pattern, a new tray. The motion sequence stays almost the same, yet someone has to open the program, change points, offsets and approach heights, test it slowly on the real cell and release it.

In companies with many variants this happens every week, on every cell, and only a few people can do it. The cell waits, production waits, and each change is made from scratch, even when the same kind of change was made a hundred times before.

The missing piece is not another programming tool. It is the logic: which parts of a robot program follow from the geometry of the part, which follow from the gripper and the fixture, and which are house convention. This challenge asks a team to work that out and use it to propose the changed program for a variant.

**Affected roles in the company**

The roles are described generically.

*Robot programmers and automation engineers* make the changes. They know which points depend on the part and which are fixed safe positions, how much clearance the gripper needs, how high to approach a tray. This knowledge is in their heads and in old programs, not in any document.

*Production and shift leads* wait for the cell. A variant whose program is not ready does not run, and the cell stands still or keeps running the old part.

*Design engineering* creates the variant. When the change is available as machine-readable data, the difference between old and new part can be computed. When it lives only in a drawing, someone has to interpret it first.

*Safety and quality* own the risk. A wrong point does not produce an error message. It moves the robot into the fixture, the part or the edge of the working area.

*System integrators* get the same request from many customers after handover and either do it unpaid or lose time on small changes.

**Description of the problem**

*What a robot program is.* A list of positions and actions: move to a safe point, approach the tray, open the gripper, move down, close, lift, move to the fixture, place, release, retract. Positions are coordinates, often defined relative to a tray, fixture or part frame.

*The variant case.* The old housing is 80 mm tall, the new one 92 mm. Almost nothing about the program changes. The sequence, the safe positions and the signals stay. What changes is the grip height, the approach height above the tray, the place position in the fixture and perhaps the tray pattern. A programmer does this in minutes, then tests it at reduced speed, and does it again for the next variant.

*So the gap is the logic, not the tool.* For each element of the program, what does it depend on? Some follows from the part geometry. Some from the gripper: finger length, opening width. Some from the fixture and the tray. And some is house convention with no derivation behind it, such as an extra 20 mm above every approach. That last part has to be learned from existing programs rather than reasoned out. Written down, this becomes a rule set that can propose a changed program and explain every change.

*What a naive solution gets wrong.* A language model asked to "adapt the program" will change numbers that look related and leave others alone. It will not know that a place position depends on the fixture, not on the part, and it will not say why it changed what it changed. In robotics a plausible-looking program is the dangerous kind.

*A neutral format to build against.* Robot vendors use proprietary languages. A simple, documented text format for positions and actions, defined by the team, is enough to show the logic. No robot, no simulator licence and no vendor software are needed.

*The safety line.* Nothing here runs on a robot unchecked. Every proposed change carries its reason. Every proposed position is checked against the allowed working area and the robot's reach before a person sees it. A technician releases it.

**Business Benefit**

- *Variants stop waiting for one person.* A changed program is proposed in minutes instead of waiting in a queue.
- *Smaller lots on existing cells.* When a variant costs minutes, it becomes economical to run more of them on the same cell.
- *Experience is captured.* Rules that live with a few programmers become a written rule set the company owns.
- *Consistency across cells and plants.* The same kind of change is made the same way everywhere.
- *Less test time on the real cell.* Changes that are checked and explained before they reach the cell need fewer slow trial runs.

How much this is worth depends on figures only a company can give: variants per month, minutes per program change, how long a cell waits. The challenge is written so a team can work without them.

---

## Anexo B: otros retos revisados

Resumen de la exploración previa, por si hubiera que cambiar de reto o reutilizar ideas.

| Categoría | Reto | Veredicto corto |
|---|---|---|
| Digital_Twin_Community | EventScout AI (agente de planificación de eventos) | Fácil, pero muy copiado |
| | AI Video Studio (videos de marketing de 20 s) | Muy vistoso; costo de APIs de video |
| | AI Showroom Agent (agente que presenta prototipos) | Estratégico; criterios claros; define el formato showroom para todos |
| Engineering_manufacturing_RD | World-Sim (agente que aprende una empresa simulada) | Original pero arriesgado; entorno dado el mismo día |
| | Groob Werke: variantes de piezas (datos maestros y precio) | Mucho valor; sin datos |
| | Groob Werke: planes de medición CMM | Primo de nuestro reto; mucho dominio de metrología |
| | Agentes sobre grafo de código legacy (COBOL + Neo4j) | Alcanzable; ya hay herramientas públicas; mucha competencia |
| | AI Agent Assurance (pentesting de agentes) | Material prometido (borrador); criterios claros |
| | Porsche: AI Race Engineer | Muy presentable; datos de simulador e inyección de fallas |
| | Porsche: video de carrera en tiempo real | El más espectacular; alto riesgo técnico |
| Enterprise_platforms | Grafo de código legacy (repetido) | Igual que arriba |
| | Platform Modernization (impacto de dependencias) | Genérico; idea de "predecir y apagar el servicio en vivo" |
| Fintech | Red Flag Hunt (verificar el pitch de una empresa) | Kit incluido y puntaje objetivo; gana la disciplina |
| | Análisis fundamental y ecosistema | Documento incompleto |
| | Trading técnico (niveles + divergencias + backtesting) | Datos de Binance gratis; especificación enorme |
| Medtech_solutions | Doctolib → Optica Viva (sincronizar citas) | Muy real; bloqueado por cuentas de prueba |
| | Change Impact Copilot (dispositivos médicos) | Patrón repetido (grafo + impacto + agentes) |
| Robotics_challenges | **Programas para variantes** | **ELEGIDO** |
| | Concepto de celda desde una consulta | El más fácil de la categoría; datos públicos |
| | Diagnóstico de paradas de celda | Medible con datos sintéticos; gran historia |
| Supply_chain_AI_solutions | Negociación con proveedores por voz | Demo más espectacular; voz en vivo arriesgada |
| | Riesgo Tier-N (GraphRAG) | Patrón repetido; datos externos gratis |
| | Efecto látigo y pronóstico | Medible y con poca competencia; menos vistoso |
| Sports_celebretiy_AI | Chief of Staff para una atleta | Clienta real, criterios claros; probablemente muy popular |

Sin revisar: `Coding_guidelines`, `github`, `Neo4j_enablement`, `Semvec_productification`.
