# Guía de UX/UI y frontend

## Propósito y fuentes

Esta guía define la apariencia y la interacción del frontend React del proyecto de adaptación de programas de robot para variantes de piezas.

- **Referencia visual:** `AIN-Brand-Guidelines-EN.pdf`, Brand Book v1.0, 23 de noviembre de 2026. Archivo recibido: `/Users/joaquinrenato.ayzano/Downloads/AIN-Brand-Guidelines-EN.pdf`.
- **Pautas extraídas:** colores, tipografía, elementos visuales, composición, tono de interfaz y criterios de frontend de las páginas 3–11 y del bloque FRONTEND de la página 13. La carga local de fuentes también se menciona en la página 12.
- **Flujo del producto:** instrucciones del usuario del 2 de diciembre de 2026 y [el informe del reto](Informe_Reto_Robot_Variantes.md).

El PDF describe otra aplicación. Se utiliza como referencia de UX/UI y frontend; su arquitectura, servicios, backend, infraestructura y funcionalidades de negocio no constituyen requisitos de este proyecto. Tampoco determina el nombre del producto ni obliga a utilizar el logotipo de AI Impact Network.

Las secciones de identidad visual recogen valores del PDF. Las secciones de interacción adaptan esa identidad al flujo acordado para este producto. Este documento es una especificación; no implica implementar la aplicación.

## Dirección visual

**Del PDF, páginas 3, 6 y 11:** interfaz luminosa, clara, ordenada y profesional. Predominan blanco y azul hielo; los tonos navy dan jerarquía y el gradiente señala acciones relevantes.

- Proporción orientativa: **70 % blanco y azul hielo, 20 % navy e ink y hasta 10 % acento**.
- Fondo general claro. Evitar el aspecto de terminal oscura, neón y negro puro en la interfaz.
- Usar el gradiente con moderación: como máximo un fragmento destacado por encabezado y una acción navy o con gradiente por sección.
- Mantener espacio suficiente entre controles, contenido y bordes.
- El chat toma de Codex las interacciones con adjuntos, operaciones y resultados y adopta la identidad visual de esta guía.

## Colores

Valores del PDF, página 6. Los nombres de token son una convención documental para su futura implementación.

| Token | Valor | Uso |
|---|---|---|
| `white` | `#ffffff` | Superficies principales y fondos |
| `ice-blue` | `#f3f7fc` | Fondo alterno, áreas secundarias y soportes de iconos |
| `navy` | `#0d2a52` | Títulos, acciones principales y jerarquía |
| `ink` | `#0b1b33` | Texto principal y texto sobre rellenos de estado |
| `text-secondary` | `#3d4b61` | Descripciones y contenido secundario |
| `text-muted` | `#6b7890` | Metadatos y ayudas |
| `line` | `#e2e9f2` | Bordes y separadores suaves |
| `line-strong` | `#cfd9e6` | Bordes con mayor definición |
| `blue` | `#1a6ff0` | Iconos, destacados y etiquetas de sección |
| `cyan-text` | `#0a85d4` | Enlaces y anillos de foco |
| `turquoise` | `#00c2f0` | Gráficos y elementos de marca; no texto |
| `gradient-start` | `#00b4ea` | Extremo turquesa izquierdo del gradiente |
| `gradient-end` | `#1a6ff0` | Extremo azul derecho del gradiente |

**Gradiente de marca:** 95°, de `#00b4ea` a `#1a6ff0`, turquesa a la izquierda y azul a la derecha. Navy y gradiente llevan texto blanco según la referencia.

### Estados

Se conserva la paleta del PDF y se adapta su significado al trabajo con geometría y simulaciones.

| Estado del producto | Relleno | Texto coloreado sobre blanco | Señal adicional |
|---|---|---|---|
| Aprobado / completado | `#34d399` | `#0f8a5f` | Check y etiqueta |
| Pendiente de revisión / advertencia | `#fbbf24` | `#b45309` | Aviso y etiqueta |
| Rechazado / error / colisión | `#f87171` | `#dc2626` | X y motivo |

Los rellenos de estado llevan texto `ink`, no blanco. Los estados de carga y espera utilizan superficies neutras y texto explícito; no se confunden con aprobación. Ningún resultado se comunica únicamente mediante color.

## Tipografía

Valores del PDF, página 7.

| Elemento | Familia y peso | Tamaño y espaciado de referencia |
|---|---|---|
| Encabezados y cifras | Outfit 700/800 | Espaciado entre letras `-0.02em` |
| Título principal de presentación | Outfit 800 | 40–66 px |
| Título de sección | Outfit 800 | 28–42 px |
| Título de tarjeta | Outfit 700 | 17 px |
| Cifra destacada | Outfit 800 | Desde 26 px |
| Etiqueta de sección | Inter 600 | 12 px, mayúsculas, espaciado `0.16em` |
| Texto introductorio | Inter 400 | 17 px, color secundario |
| Texto de contenido | Inter 400 | 15 px, interlineado 1.6 |
| Botones, etiquetas y énfasis | Inter 500/600 | Jerarquía coherente con el contenido |

- Servir **Outfit e Inter localmente**, preferentemente en formato variable; el PDF menciona `@fontsource` como opción de empaquetado.
- Fallback: Arial o sans-serif del sistema.
- Los tamaños grandes son referencias para presentación. En el espacio de trabajo, dar prioridad a la legibilidad del plano, el chat y las ocho simulaciones.
- Para código, coordenadas e identificadores, utilizar una fuente monoespaciada legible como adaptación funcional; el PDF no prescribe una familia monoespaciada.

## Componentes y medidas

Del PDF, página 9:

| Elemento | Especificación |
|---|---|
| Botón principal | Forma de píldora, fondo navy o gradiente |
| Botón secundario | Estilo ghost, con borde suave y texto visible |
| Padding de botón | 10 px vertical y 18 px horizontal |
| Tarjetas | Radio de 12–14 px; referencia de tarjeta: 14 px |
| Borde de tarjeta | 1 px, `#e2e9f2` |
| Hover de tarjeta interactiva | Borde azul y sombra suave |
| Paneles grandes | Radio de 24 px y sombra navy suave |
| Avatares | Radio de 10 px o circulares |
| Iconos | Lineales, cuadrícula de 24 px, trazo de 2 px y extremos redondeados |
| Soporte de icono | Azul sobre azul hielo, radio de 10 px |

Evitar iconos rellenos, multicolor o decoraciones 3D. Esta regla se refiere a iconografía, no a los modelos técnicos del visor.

El sitio de referencia utiliza contenido de hasta 1.180 px de ancho y separaciones de sección de 88 px, o 64 px en móvil. **Adaptación al producto:** esas medidas sirven para páginas informativas; el espacio de trabajo aprovecha el ancho y la altura disponibles para mantener útiles el plano y las simulaciones.

## Composición del espacio de trabajo

Esta sección recoge el flujo solicitado por el usuario.

### Panel izquierdo — conversación y operaciones

La aplicación abre directamente el espacio de trabajo. Una sesión nueva selecciona el primer brazo y la primera secuencia disponibles del catálogo. La cabecera permite cambiar ambos durante la sesión y conserva la selección al recargar. El catálogo de la demo presenta varias opciones y todas utilizan el mismo brazo y programa de referencia.

- Abrir el chat con la pregunta inicial «¿Qué quieres realizar hoy?».
- Adjuntar un STEP o una foto mediante el icono de clip del chat o soltando el archivo en la columna de conversación. Mostrar el nombre, el estado del adjunto y la miniatura cuando sea una imagen.
- Mensajes del usuario y respuestas de la IA, resúmenes de avance, herramientas utilizadas y resultados.
- Operaciones desplegables para consultar entradas, salidas y errores sin llenar el chat de detalles por defecto.
- Estados claros: pendiente, en curso, completado, requiere revisión y error.
- Tarjetas de revisión con **Aceptar**, **Rechazar** y **Enviar comentarios**, vinculadas al artefacto mostrado a la derecha.
- Acceso a los resultados y al archivo final cuando el flujo llegue a su liberación.

La actividad visible explica qué operación se está realizando y qué resultado produce. No se presenta como una transcripción del razonamiento interno del modelo.

### Panel derecho — espacio visual interactivo

El contenido cambia con la fase de trabajo, manteniendo el contexto de la conversación:

1. Pieza original y simulación del robot moviéndola.
2. Plano original con sus cotas para revisión.
3. Plano con selección y marcado mediante el mouse.
4. Nuevo sólido y nuevo plano, con diferencias respecto al original.
5. Cuadrícula de ocho simulaciones.
6. Resultado final, vista del programa y descarga.

- Mostrar el nombre del archivo en el adjunto de la conversación e indicar si la pieza del visor es original o variante.
- Ofrecer controles identificables para alternar sólido, plano y comparación cuando corresponda.
- Permitir girar libremente el STEP original y la variante con el mouse, acercar, desplazar y restablecer la vista. Estos controles mueven la cámara y conservan la pose física del escenario.
- Al adjuntar un STEP, mostrar la pieza giratoria en cuanto esté lista la malla. El mensaje enviado con Enter o con el botón de envío inicia la reconstrucción CAD y la preparación de la simulación original. Mostrar el avance de CAD en el chat y abrir el plano original para revisión cuando esté verificado. Ofrecer «Reproducir simulación original» cuando esté disponible.
- Usar fondos claros y colores técnicos que permitan distinguir pieza, robot, útil, trayectoria y colisión.
- Conservar la relación entre el elemento seleccionado, el comentario del chat y el cambio mostrado.

### Plano y selección visual

Cuando el original sea una foto, mostrar el croquis junto al plano generado. Señalar las cotas ilegibles o pendientes y vincular cada aclaración al rasgo correspondiente antes de aprobar el original.

Agrupar las medidas independientes pendientes en una tarjeta del chat. Al enfocar cada campo, resaltar su rasgo en la foto. Mostrar unidad y nombre del rasgo y conservar las respuestas ya introducidas al pasar de un campo a otro.

**Lo que el usuario selecciona es lo que se modifica.** El marcado determina el objetivo de edición y el mensaje aporta la operación y la cantidad. Resaltar el objetivo antes de editar. Ante conflicto con el mensaje o varias interpretaciones, pedir una aclaración. Mostrar los efectos geométricos derivados en la comparación.

- El usuario puede resaltar una arista, cota o dimensión con el mouse, como al marcar una fotografía.
- La selección tiene un trazo o contorno visible; se puede limpiar, deshacer o volver a realizar.
- Mostrar qué dimensión se ha interpretado, el valor original, la unidad y el valor propuesto antes de confirmar la variante.
- Distinguir incremento de valor absoluto: «alargar 2 cm» significa sumar 20 mm a la dimensión seleccionada.
- Cuando la selección sea ambigua, presentar la aclaración en contexto y mantener el plano disponible.
- La revisión del plano original y la revisión del sólido/plano modificado son pasos distintos.

### Revisiones humanas y AG-UI

- La interfaz presenta solicitudes de revisión en el chat mientras el panel derecho muestra el artefacto correspondiente.
- Cada tarjeta permite aceptar, rechazar o enviar comentarios; el estado pendiente permanece visible mientras no exista una decisión.
- La elección se refleja inmediatamente como decisión enviada o pendiente de confirmación, evitando dobles envíos accidentales.
- Mostrar en cada recorrido el análisis del historial y la revisión técnica de sus reglas antes de calcular el programa. Las revisiones de artefactos cubren: **plano original**, **sólido y plano modificados** y **programa final tras las simulaciones**.
- AG-UI conecta estos estados y acciones con el agente. Esta guía describe su presentación en el frontend.

### Inspección de un punto del programa

Al pulsar un punto, abrir directamente el grafo interactivo centrado en el punto y en su revisión. Mostrar versión, marco, coordenadas antes y después y regla aplicada. Desde la regla, permitir abrir las cotas, datos de celda y programas históricos que respaldan el cálculo, incluidas las excepciones. En un punto fijo mostrar el motivo de conservación. Si falta evidencia, indicarlo junto a la regla.

### Ocho simulaciones y ciclo de corrección

- El simulador recibe la pose inicial y resuelve el agarre de cada orientación. La interfaz permite inspeccionar los resultados de agarre por escenario.
- Mostrar ocho tarjetas identificadas por escenario y pose/orientación. Una cuadrícula de 4×2 es una propuesta para pantallas amplias, no una medida del PDF.
- Cada tarjeta contiene la simulación, su estado y controles para inspeccionarla en detalle.
- Mostrar una **X en la esquina superior derecha** de cada simulación fallida y un check con etiqueta cuando pasa.
- Mostrar el motivo del fallo: colisión, fuera de alcance, fuera del área permitida u otra comprobación no superada.
- Resaltar las geometrías implicadas y permitir inspeccionar el instante del fallo.
- Presentar el progreso conjunto, por ejemplo «6/8 escenarios aprobados», sin mostrarlo como liberación final.
- Ante un fallo, mostrar la propuesta explicada del director y permitir al técnico aceptarla o comentarla. Tras aceptar y corregir posiciones o parámetros del robot, actualizar la versión y mostrar la nueva ejecución de los ocho escenarios. Los resultados anteriores deben identificarse como históricos.
- Con 8/8 escenarios aprobados, presentar la revisión final. Después de la aprobación del técnico, mostrar «Descargar programa JSON» como acción principal y «Descargar informe de evidencia» como acción opcional separada. Identificar la versión en ambas.

## Adaptación a tamaños de pantalla y accesibilidad

Decisiones de UX propuestas para aplicar la identidad al espacio de trabajo:

- En escritorio, mantener chat y visualizador simultáneamente visibles y permitir ajustar su reparto de ancho.
- En pantallas estrechas, alternar conversación y visualizador mediante pestañas conservando mensajes, selección y revisión pendiente.
- Reordenar la cuadrícula de simulaciones según el ancho disponible y permitir ampliar cada escenario.
- Ofrecer foco visible, etiquetas en controles y acceso por teclado a acciones y dimensiones seleccionables.
- Complementar el marcado libre con selección explícita de cotas, útil también para teclado.
- Combinar color, icono y texto para errores y aprobaciones.
- Verificar contraste y legibilidad al aplicar los tokens, especialmente en texto pequeño y botones con gradiente.
- Mantener legibles las cotas al hacer zoom y ofrecer controles con áreas de interacción cómodas.

## Texto e imágenes

**Del PDF, páginas 8 y 10:** lenguaje directo, cercano, concreto y con frases cortas. Evitar cadenas de tecnicismos y promesas grandilocuentes.

**Adaptación:** usar mensajes que describan la operación y el resultado: «Generando plano original», «Selecciona la dimensión» o «Colisión en el escenario 3». Inglés por defecto, con selector English / Deutsch desde el inicio. La interfaz, las explicaciones y el informe de evidencia siguen el idioma elegido. Los ejemplos de este documento están escritos en español.

La recomendación de evitar robots como imágenes decorativas en la web comunitaria no excluye los robots, modelos CAD y simulaciones que constituyen el contenido funcional de este producto. Utilizar imágenes técnicas vinculadas al caso mostrado.

Si se incluye el logotipo de AI Impact Network, aplicar las páginas 4–5: original sobre fondo claro, versión invertida sobre navy, sin redibujar, deformar, recolorear ni añadir sombras o contornos. Respetar el espacio de protección equivalente a la altura del círculo de su marca y las alturas mínimas de 42 px en escritorio, 36 px en tablet y 30 px en móvil. La inclusión del logo queda pendiente de la identidad final del producto.

## Criterios de frontend

- **React**, conforme a la decisión del proyecto. Las versiones y el framework de construcción se concretarán al iniciar la implementación.
- La referencia utiliza **CSS propio con tokens de diseño**, sin Tailwind. Adoptar ese criterio como base de estilos y centralizar colores, radios, tipografía y espaciado.
- **TypeScript con comprobación estricta** como criterio de tipado extraído del apartado de tooling, sin heredar su versión concreta.
- Integrar Three.js y OrbitControls en el visor para girar, acercar y desplazar la cámara. Conservar su estado al recibirse un plano o una trayectoria. [Implementación del visor](../blueprints/FASE08-Entrada-STEP-y-visor.md)
- Fuentes locales Outfit e Inter. Organizar estilos y componentes para reutilizar las mismas tarjetas, botones, estados y revisiones en todas las fases.
- Separar en la interfaz conversación, actividad de herramientas, artefactos, solicitudes de revisión y resultados por escenario.
- La implementación futura debe preservar esta guía al integrar el visor y los controles interactivos.

## Decisiones visuales pendientes

- Nombre del producto y uso de logotipos.
- Reparto inicial de ancho entre chat y visualizador.
- Ajustes visuales adicionales que facilite el usuario.

Hasta que se concreten, mantener la identidad clara, la paleta y las tipografías de esta guía y la composición de dos paneles ya acordada.
