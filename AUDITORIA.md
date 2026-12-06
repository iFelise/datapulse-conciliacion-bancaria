# Auditoría de seguridad y calidad: DATAPULSE

**Fecha:** 6 de diciembre de 2026
**Alcance:** motor y API (`backend/app`), interfaz (`frontend/src`) y dependencias.
**Carga supuesta:** pocas personas a la vez, con archivos de hasta 5 MB y 10.000 filas.
**Rondas:** tres el mismo día. La segunda buscó resultados equivocados sin aviso y archivos pequeños capaces de bloquear el servidor; la tercera cerró los límites que quedaban y probó formatos de bancos y pasarelas.
**Métodos:** revisión del código, modelado de amenazas STRIDE, archivos hechos para romper el motor, pruebas de tamaño y de pantallas angostas, colores forzados, pip-audit, npm audit, pruebas automatizadas y axe.

## Resumen

| Resultado | |
|---|---|
| Secretos en el código | No se encontraron. La aplicación no usa claves |
| Dependencias vulnerables | 0 en Python (pip-audit) y 0 en npm |
| Hallazgos | 29 (10, 13 y 6 en cada ronda), todos corregidos |
| Pruebas | 301 del backend (100 % de líneas y ramas), 4 del frontend y 18 de punta a punta |
| Pantalla contra Excel | Los mismos totales en 25 conciliaciones con decisiones al azar |
| Accesibilidad | 0 problemas automáticos en las pantallas probadas, en escritorio y celular |

## Superficie de ataque (STRIDE)

| Amenaza | Control |
|---|---|
| **Suplantación y elevación de privilegios** | No hay cuentas, sesiones ni roles |
| **Manipulación** | Configuración validada con tipos y rangos. Los textos de los archivos nunca se convierten en fórmulas del Excel |
| **Repudio** | No aplica: no se guardan datos. El Excel conserva el motivo y la fila original de cada resultado |
| **Fuga de información** | Los archivos se descartan al terminar la petición, sin base de datos ni caché |
| **Denegación de servicio** | Límites de tamaño, filas, columnas, letras por celda, tamaño descomprimido y etiquetas XML; búsqueda de sumas acotada; máximo cuatro procesos a la vez |

## Primera ronda

**Motor**

1. **No reconocía formatos de factura comunes** como `FE-2026-001`, `001-1042` o `FV-0001042` cuando el banco escribía los ceros de otra forma.
   **Corregido:** las referencias se comparan por trozos de letras y números, sin ceros a la izquierda.
2. **Una lista abreviada como `FV-1001,1002` se leía como una sola factura** y mostraba dinero de más.
   **Corregido:** cuenta como varias facturas si la suma coincide con el pago.
3. **Un número suelto podía ganarle a la referencia completa:** un pago de `FV-1042` se podía cruzar con `NC-1042` si el valor coincidía.
   **Corregido:** si el pago menciona una factura completa, el número suelto no decide.
4. **Las palabras se tomaban como referencias.** Con «Contado» en la columna de factura, aparecía el aviso falso de factura repetida.
   **Corregido:** una referencia necesita números y no puede repetirse en más de 20 ventas.

**Servidor**

5. **Una referencia repetida miles de veces ocupaba el servidor más de dos minutos** (3.000 pagos contra 3.000 ventas).
   **Corregido:** ahora toma 0,1 segundos, y hay una prueba con 10.000 contra 10.000.
6. **Un archivo lleno de renglones vacíos usaba más de 300 MB de memoria.**
   **Corregido:** las filas vacías del final no se guardan; el mismo archivo usa menos de 30 MB.
7. **No había límite de conciliaciones simultáneas.**
   **Corregido:** se procesan cuatro a la vez; las demás esperan y, si tardan mucho, reciben un mensaje claro.
8. **El Excel de 10.000 filas tardaba 14 segundos en generarse.**
   **Corregido:** menos de 2 segundos.

**Interfaz**

9. **Las cifras de miles de millones se montaban sobre la columna vecina.**
   **Corregido:** la columna se ajusta a la cifra más larga.
10. **Faltaban ajustes de accesibilidad que axe no detecta:** el foco se perdía al mostrar el resultado y, con colores forzados, desaparecía el gráfico del avance y no se distinguía el filtro activo.
    **Corregido:** el foco pasa al título del resultado, y las barras, los totales y los filtros se ven en ese modo.

## Segunda ronda

**Resultados equivocados sin aviso**

11. **Las salidas se contaban como entradas** si el banco escribe todos los valores en positivo y los distingue con una columna D/C.
    **Corregido:** la columna se detecta y se puede elegir. Si una fila no se entiende, queda fuera con su motivo.
12. **Un pago repetido se conciliaba solo con otras facturas** del mismo cliente si la suma coincidía, aunque mencionara una factura ya pagada.
    **Corregido:** queda por revisar y nombra la factura mencionada.
13. **Las facturas anuladas y las notas crédito en positivo contaban como ventas.**
    **Corregido:** quedan fuera con su motivo. «Cancelada» no se excluye, porque suele significar pagada.
14. **Una comilla sin cerrar en el CSV se tragaba las filas siguientes.**
    **Corregido:** el archivo se rechaza y el mensaje dice en qué fila está.
15. **En una columna con tres decimales, `950.500` se leía como 950 mil** y `1234.500` como 1.234,5.
    **Corregido:** si la columna demuestra que usa tres decimales, todas sus filas se leen igual.
16. **El Excel podía no coincidir con la pantalla** si se cambiaba el margen o un archivo mientras se conciliaba.
    **Corregido:** el Excel usa exactamente los datos del resultado visible.

**Archivos pequeños que bloqueaban el servidor**

17. **Una celda con 130.000 cifras lo ocupaba un minuto.** **Corregido:** los textos largos se descartan antes de analizarlos.
18. **Un Excel con datos en la fila 900 millones, o en la última columna, no terminaba de leerse.** **Corregido:** hay un tope de filas recorridas y solo se leen 60 columnas.
19. **Un Excel de 174 KB tardaba 40 segundos** por sus millones de textos. **Corregido:** se cuentan las etiquetas antes de abrirlo; se rechaza en menos de un segundo.
20. **Un texto enorme citado desde miles de celdas, o cientos de hojas que apuntan a la misma parte del archivo,** repetían el trabajo sin fin. **Corregido:** ambos se rechazan.

**Otros**

21. **No se leían fechas como `03-nov-2026 10:22` ni valores como `500.000 CR`.** **Corregido.**
22. **Si un servidor intermedio respondía una página, el error salía en inglés técnico,** y la animación de entrada ensanchaba la página por un instante. **Corregido.**
23. **Las versiones de Python no estaban fijadas.** **Corregido:** `requirements.lock` guarda las versiones probadas y auditadas.

## Tercera ronda

Se usaron muestras sintéticas públicas que imitan las exportaciones de Bancolombia, BBVA, Santander, CaixaBank, Mercado Pago y otros servicios ([bank-csv-quirks](https://github.com/MercaOps/bank-csv-quirks)).

24. **Los saldos y totales con fecha contaban como pagos,** como en el reporte de Mercado Pago. **Corregido:** quedan fuera con su motivo, igual que los títulos repetidos a mitad de la tabla.
25. **No se leía el Excel antiguo (.xls),** un formato que todavía entregan algunos bancos. **Corregido.** Si el archivo es una página web con ese nombre, el mensaje lo explica.
26. **No se leían las fechas sin año** (`3/11`, `03-nov`). **Corregido:** el año sale del periodo escrito sobre la tabla o se pide. Un extracto de diciembre a enero queda repartido entre los dos años.
27. **No se podía aclarar si `950.500` son miles o decimales** cuando nada en la columna lo demuestra. **Corregido:** la pantalla dice cómo lo lee y permite cambiarlo.
28. **Dos comillas sueltas en un CSV podían esconder una fila** dentro de otra. **Corregido:** el archivo se rechaza y se indica la fila.
29. **El aviso de error seguía en pantalla después de corregir las columnas.** **Corregido.**

## Límites conocidos

- Las pruebas usan archivos ficticios o sintéticos; falta validar con extractos reales.
- Los valores con otra moneda escrita (`350,00 EUR`) no se leen: sumarlos como pesos daría un resultado falso.
- Los extractos en PDF no se leen; la aplicación pide el Excel o el CSV.
- El límite por dirección IP, HTTPS y la política de contenido (CSP) corresponden al servidor donde se publique.
