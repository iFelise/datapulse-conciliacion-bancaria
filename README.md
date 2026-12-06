# DATAPULSE: conciliación bancaria

Aplicación web que cruza el extracto del banco con las ventas, explica cada diferencia y entrega un Excel listo para el contador.

> **Proyecto demostrativo.** La empresa, los clientes, el banco y las cifras son ficticios.

![Hoja de conciliación](docs/hoja.png)

**Contenido:** [El reto](#el-reto) · [Cómo funciona](#cómo-funciona) · [Cómo decide](#cómo-decide) · [Funcionalidades](#funcionalidades) · [Diseño](#diseño) · [Arquitectura](#arquitectura) · [Seguridad](#seguridad-y-privacidad) · [Calidad](#calidad) · [Alcance y límites](#alcance-y-límites)

## El reto

Conciliar es comparar dos listas que deberían decir lo mismo y casi nunca lo hacen: un cliente paga tres facturas juntas, otro descuenta una retención, otro consigna sin referencia y otro paga dos veces. En muchas pymes eso se resuelve a mano, renglón por renglón.

DATAPULSE hace ese punteo y deja a la persona solo las dudas:

- **Lo que cuadra queda marcado**, con el motivo a la vista.
- **Lo dudoso se pregunta**, con una propuesta y la razón de la duda.
- **Lo que falta se señala**, del lado del banco o del lado de las ventas.

## Cómo funciona

1. **Entran dos archivos:** los movimientos del banco y las ventas del mismo periodo, en Excel o CSV.
2. **La aplicación propone qué columna es cada cosa** y muestra las primeras filas para comprobarlo.
3. **Cruza los movimientos** y separa lo conciliado, lo dudoso y lo que falta.
4. **La persona resuelve las dudas** con dos botones: «Sí cuadra» o «No cuadra».
5. **Sale un Excel para el contador**, con el resumen y el motivo de cada resultado.

El proyecto incluye un mes de ejemplo, de una empresa ficticia, que se carga con un clic:

| | Banco | Ventas |
|---|---:|---:|
| Total del periodo | $ 57.314.500 | $ 59.522.200 |

De los 69 renglones resultantes, 57 quedan conciliados sin intervención, 5 piden revisión, 3 pagos no tienen venta y 4 ventas no tienen pago. Otras 7 filas, como la nómina o la cuota de manejo, quedan fuera con su motivo.

## Cómo decide

El motor va de la evidencia más fuerte a la más débil y nunca usa un movimiento dos veces.

| Paso | Qué compara | Resultado |
|---|---|---|
| 1 | Misma referencia y mismo valor | Conciliado. Si las fechas están muy lejos, por revisar |
| 2 | Referencias que suman: un pago de varias facturas o una factura pagada por partes | Conciliado si la suma es exacta; si falta o sobra dinero, por revisar |
| 3 | Mismo valor y fecha cercana, con el nombre del cliente para desempatar | Conciliado si es la única opción; si hay varias, por revisar |
| 4 | Un pago que suma varias facturas del mismo cliente, sin referencia | Conciliado solo si el banco nombra al cliente y hay una única combinación |

Estos son casos del ejemplo, con la explicación que muestra la pantalla:

| Pago en el banco | Venta | Explicación |
|---|---|---|
| `PAGO FV-1101` por $ 2.340.000 | FV-1101 por $ 2.400.000 | El pago menciona FV-1101, pero faltan $ 60.000 (2,5 %). Puede ser una retención o una comisión. |
| `ABONO FV-1102` por $ 900.000 | FV-1102 por $ 1.800.000 | El pago menciona FV-1102, pero faltan $ 900.000. Puede ser un abono parcial. |
| `CONSIGNACION EN OFICINA` por $ 744.900 | FV-1099 y FV-1100 | El pago es la suma exacta de 2 ventas del mismo cliente, sin una referencia que lo confirme. |
| `PAGO PSE FV-1105`, por segunda vez | Ninguna | FV-1105 ya se cruzó con la fila 65 del banco. Puede ser un pago repetido. |

## Funcionalidades

**Lectura de archivos**
- Excel (.xlsx y .xls) y CSV, con cualquier separador y codificación habitual.
- Encuentra la tabla aunque el banco ponga antes el titular, la cuenta y el periodo.
- Propone qué columna es la fecha, el valor, la referencia y el cliente; todo se puede corregir.
- Entiende valores como `$ 1.234.567,89`, `1,234,567.89`, `(50.000)` o `50.000-`, entradas y salidas en columnas separadas o marcadas con D y C, y fechas en varios formatos, incluso sin año.
- Deja fuera las facturas anuladas, las notas crédito, los saldos y los totales, con su motivo.

**Cruce**
- Reconoce la factura aunque aparezca como `FV-1042`, `FV 0001042` o `1042`.
- El margen de días entre la venta y el pago se puede ajustar, de 0 a 60.
- Detecta posibles retenciones, abonos parciales, pagos repetidos, facturas duplicadas y pagos tardíos.

**Revisión y entrega**
- Cada duda se resuelve con «Sí cuadra» o «No cuadra», con opción de deshacer. Un cruce automático también se puede separar.
- Filtros por resultado y búsqueda por factura, cliente o valor.
- Excel con resumen, cruces, pendientes, faltantes de cada lado y filas que quedaron fuera, cada una con su motivo y su número de fila original.

| Columnas detectadas | Dudas por revisar | Celular |
|---|---|---|
| ![Columnas](docs/columnas.png) | ![Dudas](docs/revisar.png) | ![Celular](docs/celular.png) |

## Diseño

La interfaz se lee como un informe bancario impreso con **dos tintas**: azul para el banco y vino para las ventas. Donde se montan aparece una tercera, oscura, y esa es la respuesta: lo oscuro cuadra y lo que conserva su color está solo.

| | |
|---|---|
| Totales | Banco, ventas y diferencia, con una barra que los compara a todo el ancho |
| Barras | En cada cruce, los bordes coinciden solo si los valores coinciden; la diferencia queda a la vista. El color siempre va acompañado de texto |
| Sobriedad | Fondo blanco y líneas finas. El color fuerte se reserva para las barras |
| Tipografía | **Piazzolla**, con remates marcados, para títulos y totales; **Commissioner** para renglones y controles |

![Pantalla de inicio](docs/inicio.png)

## Arquitectura

```
┌──────────────────────┐    archivos + columnas    ┌──────────────────────────────┐
│ React + TypeScript   │ ────────────────────────▶ │ FastAPI (Python)             │
│ Revisión y decisiones│ ◀──────────────────────── │ leer ▸ cruzar ▸ explicar     │
└──────────────────────┘    resultado o Excel      └──────────────────────────────┘
```

El servidor no tiene base de datos ni guarda archivos. El cruce es determinista: para generar el Excel se repite con los mismos archivos y se le aplican las decisiones de la persona.

```
backend/
  app/parsing.py    Valores y fechas
  app/reader.py     Archivos, fila de títulos y columnas
  app/matching.py   Motor de conciliación
  app/report.py     Excel para el contador
  app/main.py       API: vista previa, conciliación e informe
  app/sample.py     Genera los archivos de ejemplo
  tests/            Pruebas del motor y de la API
frontend/
  src/lib/          Cliente de la API y cálculo de la hoja
  src/components/   Tintas, archivos y hoja
  public/ejemplo/   Extracto y ventas ficticios
  e2e/              Pruebas de punta a punta y de accesibilidad
```

## Tecnologías

| Capa | Tecnología | Motivo |
|---|---|---|
| Backend | FastAPI y Python 3.13 | API tipada y buen ecosistema para procesar datos |
| Excel | openpyxl y xlrd | Leen .xlsx y .xls, y escriben el informe, sin necesitar Excel instalado |
| Frontend | React 19, TypeScript y Vite | Interfaz rápida y tipada |
| Estilos | Tailwind CSS 4 y CSS propio | Tokens de diseño y una interfaz hecha a la medida |
| Pruebas | Pytest, Vitest, Playwright y axe | Motor, interfaz, flujos completos y accesibilidad |

## Seguridad y privacidad

- Los archivos se procesan en la misma petición y se descartan. No se guardan ni se envían a otros servicios.
- Límites de tamaño, filas y columnas, y rechazo de archivos hechos para bloquear el servidor.
- Los textos de los archivos nunca se convierten en fórmulas dentro del Excel generado.
- 0 dependencias con vulnerabilidades conocidas (pip-audit y npm audit).

El análisis completo está en [AUDITORIA.md](AUDITORIA.md).

## Calidad

- **Ninguna fila se pierde.** 150 conciliaciones aleatorias comprueban que cada movimiento termina en un solo lugar y que todo cruce automático suma lo mismo en ambos lados.
- **301 pruebas del backend, con el 100 % de líneas y ramas cubiertas** en el motor y la API.
- **Los valores se calculan en centavos enteros**, sin errores de redondeo.
- **Archivos grandes:** el motor se prueba con 10.000 pagos contra 10.000 ventas.
- **9 flujos de punta a punta**, cada uno en escritorio y celular, contra el backend real, con auditoría automática de accesibilidad en las pantallas principales.

## Alcance y límites

Esta versión resuelve una conciliación completa, de los dos archivos al Excel. Lo que conviene saber:

- **Solo se ha probado con archivos ficticios**, entre ellos muestras públicas que imitan las descargas de varios bancos. Falta validarla con extractos reales.
- **Cada archivo** puede pesar hasta 5 MB y tener hasta 10.000 filas.
- **No lee PDF** ni valores con otra moneda escrita, como `350,00 EUR`.
- **No guarda nada:** al cerrar la página se pierden las decisiones, y la aplicación lo avisa antes.

Los siguientes pasos naturales serían:

- Recordar las columnas de cada banco.
- Unir a mano dos movimientos que quedaron sueltos.
- Arrastrar los pendientes de un mes al siguiente.
