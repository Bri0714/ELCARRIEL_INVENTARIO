# Historial: validación de la reorganización

Fecha: 3 de diciembre de 2026.

## Alcance

Reubicación de los componentes existentes y actualización de importaciones. Sin cambios de lógica, interfaz ni integración con los módulos operativos. Las pruebas se incorporan al repositorio con datos sintéticos y sin referencias a archivos privados.

## Comprobaciones

- 44 pruebas aprobadas, sin errores, fallos ni omisiones (3.094 s).
- 36 funciones y clases conservan sus cuerpos exactamente, comprobado comparando sus árboles de sintaxis antes y después.
- Misma definición SQL de la migración V1 y misma huella que la base instalada.
- Pruebas de guardado, consulta, relaciones, validación, bloqueo, escritura denegada, falta de espacio simulada, concurrencia y reversión de transacciones.
- Restauración y repetición de la migración verificadas en bases temporales.
- Contrato del repositorio separado de la implementación y rutas de importación verificadas.
- Sin importaciones restantes del paquete anterior history; sin rutas privadas en las pruebas.

## Rendimiento

40 muestras por caso y 3 de preparación. P95 por rango más cercano. Datos sintéticos; conexiones nuevas para cada consulta o guardado medido. La caché de 64 MiB se usa únicamente para preparar el volumen, sin cambiar la configuración de la aplicación.

| Eventos | Consulta 25 filas: mediana / P95 (ms) | Filtro fechas: mediana / P95 (ms) | Guardado con historial: mediana / P95 (ms) |
| ---: | ---: | ---: | ---: |
| 1000 | 4.993 / 5.987 | 5.036 / 7.899 | 18.905 / 29.860 |
| 10000 | 2.622 / 4.180 | 8.652 / 14.319 | 17.771 / 23.083 |
| 100000 | 3.460 / 4.537 | 58.903 / 112.925 | 16.441 / 20.872 |

El mayor P95 de las consultas medidas fue 112.925 ms. El ensayo de volumen no mide la interfaz ni implica que ya estén conectados los eventos de los otros módulos.

La reorganización no altera los algoritmos de consulta ni sus índices. Los tiempos son mediciones locales y pueden variar según el equipo y su carga; no se presentan como una garantía absoluta de latencia.

## Reproducción

Desde la raíz del proyecto:

```powershell
python -B -m unittest discover -s tests -v
python -B -m tests.benchmark_history
```

El proceso de aplicación verifica los archivos existentes antes y después, respalda las fuentes reubicadas y compara la base en modo de solo lectura. No ejecuta comandos de Git ni actualiza el esquema de la base real.

Las pruebas E2E de la pantalla y de la integración operativa quedan para sus etapas, porque en esta entrega no se añaden esas funciones.

## Comparación controlada de rendimiento

La primera pasada de volumen tuvo un P95 de 112,925 ms en el filtro de fechas, superior a la referencia de 100 ms usada anteriormente. Se conservó ese resultado y se investigó sin cambiar los algoritmos de Historial.

Se midieron ambas estructuras sobre el mismo archivo con 100.000 eventos sintéticos, alternando el orden, con 5 preparaciones y 40 muestras por versión. Ambas devolvieron exactamente los mismos registros.

| Versión | Mediana (ms) | P95 (ms) | Máximo (ms) |
| --- | ---: | ---: | ---: |
| Anterior | 55.832 | 66.883 | 84.263 |
| Reorganizada | 55.434 | 71.825 | 81.082 |

Esta comparación no muestra un aumento material en la mediana ni una diferencia de P95 superior al margen de referencia de 10 ms. No atribuye los tiempos variables a una causa del sistema operativo ni garantiza ausencia de picos. Las pruebas de rendimiento de la integración real se repetirán en su etapa.
