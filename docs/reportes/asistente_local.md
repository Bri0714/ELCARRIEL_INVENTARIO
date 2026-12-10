# Asistente local de Reportes

En **Asistente de IA**, escribe una solicitud en el chat y pulsa **Enviar**. La respuesta incluye fuente, filtros, totales y una vista de hasta tres filas. **Guardar PDF** exporta todas las filas de esa respuesta con la plantilla corporativa. En **Reporte manual** puedes elegir cualquiera de las fuentes disponibles, aplicar los filtros y exportar el mismo diseño sin depender de Ollama.

Puedes pedir inventario, entradas por fecha de registro, bajas auditadas, asignaciones, préstamos y devoluciones. El asistente admite filtros, columnas disponibles y agrupaciones con conteo. Usa una sola fuente por consulta. Si hay más de 1.000 registros, acota el período o el filtro. Las bajas se consultan desde que existe auditoría y los cortes históricos requieren otro flujo.

## Preparar cada computador

1. Instala Ollama en el computador donde ejecutarás EL CARRIEL.
2. Desactiva las funciones de nube con `disable_ollama_cloud: true` en la configuración local de Ollama o con `OLLAMA_NO_CLOUD=1` y reinicia el servicio. Conserva la escucha local predeterminada.
3. Descarga el modelo mediante `ollama pull qwen3:4b`. Este paso necesita conexión al repositorio de modelos.
4. Abre la aplicación y envía una pregunta desde **Asistente de IA**. El reporte manual sigue disponible si falta el modelo o si Ollama está apagado.

El adaptador usa únicamente `127.0.0.1:11434` con el modelo `qwen3:4b`. No sigue redirecciones ni usa proxies. Envía el texto de la solicitud, la fecha de referencia y las reglas del reporte. Las filas de SQLite y el PDF se procesan en la aplicación.

## Capas y comprobación

La vista delega la solicitud al controlador. El servicio valida la elección de fuente, columnas y filtros del modelo. El repositorio conversacional ejecuta consultas parametrizadas de solo lectura. El PDF usa el resultado de la conversación y la plantilla compartida.

Para comprobar el piloto, usa una base temporal con registros ficticios. Incluye una solicitud válida con fechas, una pregunta ajena al negocio, una operación de escritura fuera de alcance y un fallo de conexión. Verifica la vista previa, el PDF y que la base conserve el mismo contenido.
