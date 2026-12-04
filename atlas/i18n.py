"""Session language, UI translations and optional English data overlays."""
from .codes import CODE_LABELS_ES, CODE_LABELS_EN
import hashlib
import re
import json
from functools import lru_cache
from contextvars import ContextVar
from pathlib import Path

import streamlit as st

TRANSLATIONS = {
    'Construcción': 'Construction',
    'cita verificada': 'verified quotation',
    'cifra en la página': 'number on the page',
    'la cita no trae la cifra': 'quotation does not contain the number',
    'no aparece en la fuente': 'not found in the source',
    'fuente inaccesible': 'source unavailable',
    'sin verificar': 'unverified',
    'Inicio': 'Home',
    'Encargos': 'Requests',
    'Panorama': 'Overview',
    'Informe': 'Report',
    'Evaluar idea': 'Evaluate idea',
    'Personas': 'People',
    'Mapa': 'Map',
    'Empresa': 'Company',
    'Comparar': 'Compare',
    'Rejilla': 'Grid',
    'Preguntar': 'Ask',
    'Trabajos': 'Jobs',
    'Revisión': 'Review',
    'Métodos': 'Methods',
    'Simulador': 'Simulator',
    'Rentabilidad': 'Profitability',
    '<div class="atlas-brand"><div class="wordmark">Atlas<span>.</span></div><p>Observatorio de robótica</p></div>': '<div class="atlas-brand"><div class="wordmark">Atlas<span>.</span></div><p>Robotics observatory</p></div>',
    'Explorar y trabajar': 'Explore and work',
    '<div class="sidebar-foot"><strong>Quién paga y quién espera</strong>Un archivo de empresas, fuentes<br>y preguntas abiertas.</div>': '<div class="sidebar-foot"><strong>Who pays and who waits</strong>An archive of companies, sources<br>and open questions.</div>',
    'Investigación lanzada. Consulta el avance en Trabajos y actualiza la página.': 'Research launched. Check progress in Jobs and refresh the page.',
    'Atlas de robótica': 'Robotics Atlas',
    'Registro auditado o folleto': 'Audited filing or prospectus',
    'Lo que dice la empresa': 'What the company says',
    'Lo que reportan prensa y analistas': 'What the press and analysts report',
    'Lo que ve quien lo opera': 'What operators see',
    'De las notas de investigación': 'From the research notes',
    'Guardado en el archivo compartido: cualquiera que abra Atlas lo puede ver.': 'Saved in the shared archive: anyone who opens Atlas can see it.',
    'Sin guardar: desaparece cuando la aplicación se reinicia.': 'Not saved: it disappears when the app restarts.',
    '¿Guardar este resultado? Si lo guardas, queda en el archivo compartido y cualquiera que abra Atlas lo puede ver. Si no decides, desaparece cuando la aplicación se reinicia.': 'Keep this result? If you save it, it goes to the shared archive and anyone who opens Atlas can see it. If you do not decide, it disappears when the app restarts.',
    'Guardar en el archivo compartido': 'Save to shared archive',
    'Descartar': 'Discard',
    '**Falso método.** ': '**False method.** ',
    'Aún no se han registrado preguntas abiertas.': 'No open questions have been recorded yet.',
    'Par de brazos colaborativos': 'Collaborative arm pair',
    'Mismo fundador, mismo mercado': 'Same founder, same market',
    'Compra por 900 millones': 'Acquisition for 900 million',
    'Estructura de costos primero contra 13 años sin cerrarla': 'Cost structure first versus 13 years without closing it',
    'Mismo producto, precio de 2 a 5 por ciento': 'Same product, 2 to 5 percent of the price',
    'Cuadrúpedo industrial de inspección, Suiza contra China': 'Industrial inspection quadruped, Switzerland versus China',

    'Fuente: notas de investigación internas, no públicas': 'Source: internal research notes, not public',
    'Investigación lanzada. El avance y el resultado quedan en Trabajos.': 'Research launched. Progress and results are saved in Jobs.',
    'Análisis en curso. El avance y el documento quedan en Informe y Trabajos.': 'Analysis in progress. Progress and the document are saved in Report and Jobs.',
    'Definiendo qué empresas entran': 'Defining which companies to include',
    'Reuniendo la evidencia verificada': 'Gathering verified evidence',
    'Reescribiendo un borrador flojo': 'Rewriting a weak draft',
    'Revisando cada cifra contra su fuente': 'Checking each number against its source',
    'Listo': 'Ready',
    'Arrancando': 'Starting',
    'Continuar desde este trabajo': 'Continue from this job',
    'La consulta conserva el contexto y la evidencia de esta conversación. Ampliar busca fuentes nuevas y guarda un trabajo enlazado al anterior.': 'The query keeps the context and evidence of this conversation. Expand searches new sources and saves a job linked to the previous one.',
    'sin segmento': 'no segment',
    'Evaluación en curso. Actualiza Evaluar idea para ver el avance y el documento.': 'Evaluation in progress. Refresh Evaluate idea to see progress and the document.',
    'El documento aparece aquí al terminar. Usa Actualizar estado para ver el avance.': 'The document appears here when finished. Use Refresh status to see progress.',
    'No se encontró el documento guardado.': 'The saved document was not found.',
    'Revisión editorial pendiente: hay pasajes marcados en el documento.': 'Editorial review pending: the document contains flagged passages.',
    'Descargar Markdown': 'Download Markdown',
    'Descargar Word': 'Download Word',
    'Descargar con citas': 'Download with citations',
    'Todavía no hay un resultado para leer.': 'There is no result to read yet.',
    'Borrador por revisar: hay cifras o citas que no pasaron el control automático.': 'Draft for review: some numbers or citations failed automatic checks.',
    'Se conserva la lectura anterior. Este intento queda en el historial de versiones.': 'The previous reading is preserved. This attempt is saved in version history.',
    'Siguiente pregunta o ampliación': 'Next question or expansion',
    'Investigador para ampliar': 'Researcher for expansion',
    'Preguntar sobre este trabajo': 'Ask about this job',
    'Ampliar investigación en la web': 'Expand research on the web',
    'Escribe qué quieres preguntar o ampliar.': 'Enter what you want to ask or explore.',
    'Estado del archivo': 'Archive status',
    'Abrir fuente': 'Open source',
    'Pasajes marcados para revisión': 'Passages flagged for review',
    'Síntesis automática. El control de citas y cifras no confirma la interpretación de cada afirmación.': 'Automatic synthesis. Citation and number checks do not confirm the interpretation of each claim.',
    'Investigación parcial. No se completaron: ': 'Partial research. Not completed: ',
    '. Consulta sus fuentes antes de usar la conclusión.': '. Check its sources before using the conclusion.',
    '¿Cuál tiene evidencia de clientes industriales? ¿Qué falta para comparar costos?': 'Which has evidence of industrial customers? What is missing to compare costs?',
    ' registros visibles de ': ' visible records out of ',
    ' con cita literal\n\n': ' with literal quotations\n\n',
    ' por revisar\n\n': ' to review\n\n',
    ' trabajos en curso': ' jobs in progress',
    'Derivada: ': 'Derived: ',
    'Fuente caída desde ': 'Source unavailable since ',
    'Esta lectura cita evidencia que ahora requiere revisión: ': 'This reading cites evidence that now requires review: ',
    'Consultar evidencia citada (': 'View cited evidence (',
    'Fuente: ': 'Source: ',
    'Consultando la evidencia de este trabajo': "Consulting this job's evidence",
    'No se pudo responder: ': 'Could not answer: ',
    'Un análisis de la evidencia verificada, con la rejilla aplicada.': 'An analysis of verified evidence, with the grid applied.',
    'Mesa de escritura': 'Writing desk',
    'Pedido de análisis': 'Analysis request',
    'Segmento opcional': 'Optional segment',
    'Redactor': 'Writer',
    'dato a ': 'data as of ',
    'Dame un análisis sobre cuadrúpedos': 'Give me an analysis of quadrupeds',
    'Escribir análisis': 'Write analysis',
    '#### Análisis anteriores': '#### Previous analyses',
    'Seleccionar informe': 'Select report',
    'Actualizar estado': 'Refresh status',
    'Automático': 'Automatic',
    'Abrir una investigación.': 'Open an investigation.',
    'Consulta lo que sabemos o empieza una investigación con fuentes nuevas.': 'Query what we know or start research with new sources.',
    'Mesa de investigación': 'Research desk',
    'Pregunta o pedido': 'Question or request',
    'Actualizar': 'Refresh',
    'Con la base: consulta la evidencia guardada. En la web: amplía el archivo con fuentes nuevas.': 'From the database: query saved evidence. On the web: expand the archive with new sources.',
    'Escribe tu pregunta o el tema que quieres investigar': 'Enter your question or the topic you want to research',
    'Opciones de investigación': 'Research options',
    'Investigador web': 'Web researcher',
    'Las consultas a la base usan el modelo disponible. El investigador web busca evidencia nueva y guarda el resultado en Trabajos.': 'Database queries use the available model. The web researcher finds new evidence and saves the result in Jobs.',
    'Responder con la base': 'Answer from the database',
    'Investigar en la web': 'Research on the web',
    'Retomar una investigación': 'Resume an investigation',
    'Las relaciones del sector.': 'Relationships in the sector.',
    'Explora empresas, personas, eventos y compradores. Selecciona un nodo para abrir su evidencia.': 'Explore companies, people, events and buyers. Select a node to open its evidence.',
    'Mapa de robótica': 'Robotics map',
    'Enfocar panel IROS': 'Focus IROS panel',
    'Descargar mapa sin conexión': 'Download offline map',
    'Consultando la base': 'Consulting the database',
    'En curso (': 'In progress (',
    'Quién compra, qué se vende y qué falta demostrar.': 'Who buys, what is sold and what remains to be demonstrated.',
    'Panorama del sector': 'Sector overview',
    'Cifras sin respaldo en los hechos citados: ': 'Numbers unsupported by cited facts: ',
    'Segmento': 'Segment',
    'En este segmento': 'In this segment',
    'Seguir investigando': 'Continue researching',
    'Descargar reporte': 'Download report',
    'La misma pregunta, empresa por empresa.': 'The same question, company by company.',
    'Plazo, venta repetida, sustituto y margen.': 'Time to self-support, repeated sale, substitute and margin.',
    'Rejilla de análisis': 'Analysis grid',
    'Clase de veredicto': 'Verdict class',
    'Todos': 'All',
    'Todas': 'All',
    'sin dato': 'no data',
    '"sin dato" es un blanco honesto: se buscó y no hay fuente.': '"no data" is an honest blank: searched, but no source was found.',
    ' con cita literal. Las cifras conservan la fecha y el contexto de su fuente.': ' with literal quotations. Numbers retain the date and context of their source.',
    'Investigaciones para leer o ampliar': 'Research to read or expand',
    'Abrir trabajo y continuar': 'Open job and continue',
    'Todavía no hay una investigación completa de este segmento.': 'There is no completed research for this segment yet.',
    'Actualizar esta lectura': 'Update this reading',
    'Genera una nueva síntesis a partir de la evidencia guardada en este segmento.': 'Generate a new synthesis from the evidence saved in this segment.',
    'Lectura': 'Reading',
    'Empresas': 'Companies',
    'Evidencia': 'Evidence',
    'Preguntas abiertas': 'Open questions',
    'Cada registro mantiene su fuente, cita y estado de verificación.': 'Each record keeps its source, quotation and verification status.',
    'Clase': 'Class',
    'sin base': 'insufficient evidence',
    'Abrir respuestas de': 'Open answers for',
    'Plazo': 'Time to self-support',
    'Venta repetida': 'Repeated sale',
    'Sustituto': 'Substitute',
    'Margen': 'Margin',
    'Directorio de empresas': 'Company directory',
    'evidencias visibles': 'visible evidence records',
    'Generar o actualizar síntesis con la base': 'Generate or update synthesis from the database',
    'Una lectura todavía por construir.': 'A reading still to be built.',
    'Ya puedes explorar las empresas y sus fuentes. Cuando haya evidencia suficiente, usa «Actualizar esta lectura» para preparar la síntesis del segmento.': 'You can already explore companies and their sources. When there is enough evidence, use "Update this reading" to prepare the segment synthesis.',
    'Todavía no hay evidencia que haya pasado la verificación.': 'No evidence has passed verification yet.',
    'Voces de fuera': 'Outside voices',
    'Aún no se han registrado preguntas abiertas. Esto no significa que la investigación esté completa.': 'No open questions have been recorded yet. This does not mean the research is complete.',
    ' pasan la rejilla. "Sin base" es un blanco honesto: falta evidencia para juzgar.': ' pass the grid. "Insufficient evidence" is an honest blank: evidence is missing to judge.',
    'Capital': 'Capital',
    'Valuación': 'Valuation',
    'Ingresos': 'Revenue',
    'Utilidad o pérdida': 'Profit or loss',
    'Precio por unidad': 'Price per unit',
    'Todavía no hay indicadores financieros que hayan pasado la verificación.': 'No financial indicators have passed verification yet.',
    '**Quién paga.** ': '**Who pays.** ',
    '#### Evolución de cifras verificadas': '#### Verified figures over time',
    '#### Personas vinculadas': '#### Related people',
    '#### Productos': '#### Products',
    '#### Dueños, compras y socios': '#### Owners, acquisitions and partners',
    'Poner los datos en perspectiva.': 'Put the data in perspective.',
    'Compara empresas a partir de cifras con fuente.': 'Compare companies using figures with sources.',
    'Comparaciones frecuentes': 'Common comparisons',
    'Empresas (2 a 4)': 'Companies (2 to 4)',
    'Notas originales del investigador': 'Original researcher notes',
    'Borradores anteriores a la síntesis; pueden contener afirmaciones pendientes de revisión.': 'Drafts from before the synthesis; they may contain claims pending review.',
    'Comprador aún sin documentar.': 'Buyer not yet documented.',
    'Fuentes de los indicadores': 'Indicator sources',
    '**Plazo que exige la unidad.** ': '**Time required to support the unit.** ',
    '  \n**La venta se repite.** ': '  \n**The sale repeats.** ',
    'No se encontró: ': 'Not found: ',
    'Elegir empresas': 'Choose companies',
    'Elige 2 a 4 empresas': 'Choose 2 to 4 companies',
    'Escribir comparación': 'Write comparison',
    'Eje horizontal': 'Horizontal axis',
    'Eje vertical': 'Vertical axis',
    'Escala logarítmica en el eje vertical': 'Logarithmic vertical axis',
    'Se muestra el mayor valor registrado por empresa. Las fechas pueden variar; no es una serie temporal.': 'Shows the largest recorded value per company. Dates may vary; this is not a time series.',
    'No hay suficientes cifras comparables.': 'There are not enough comparable figures.',
    'Volver a la fuente.': 'Return to the source.',
    'Revisa qué sostiene cada cifra y decide qué entra al archivo.': 'Review what supports each figure and decide what enters the archive.',
    'Revisión de evidencia': 'Evidence review',
    'Aprobar registra tu revisión y conserva el resultado del verificador. Una cifra aislada en la página o un cálculo pendiente no entran al mapa ni a las respuestas.': "Approve records your review and preserves the verifier's result. An isolated number on a page or a pending calculation does not enter the map or answers.",
    'Vigencia de fuente': 'Source freshness',
    'Volver a verificar lo que falló': 'Reverify failed records',
    'Aprobar todo lo verificado': 'Approve all verified records',
    'Estado de verificación': 'Verification status',
    'Antigua': 'Old',
    'Resumiendo la evidencia del segmento': 'Summarizing segment evidence',
    'La nueva síntesis necesita revisión. Se conserva la última versión publicada.': 'The new synthesis needs review. The last published version is preserved.',
    'Año': 'Year',
    'Valor': 'Value',
    'Fuentes de la serie': 'Time series sources',
    '* · [fuente](': '* · [source](',
    'Cifras que no pasaron la verificación (': 'Figures that failed verification (',
    '#### Cifras alineadas por medida': '#### Figures aligned by measure',
    ' empresas con ambos datos. Sin dato para alguno de los dos ejes: ': ' companies with both values. Missing data for at least one axis: ',
    'Clasificar veredictos pendientes': 'Classify pending verdicts',
    'Fuente caída': 'Unavailable source',
    'Aprobar': 'Approve',
    'Rechazar': 'Reject',
    'Archivo de investigación': 'Research archive',
    'No se pudo actualizar la síntesis: ': 'Could not update the synthesis: ',
    'Abre la ficha para leer la respuesta completa': 'Open the profile to read the full answer',
    'Veredicto': 'Verdict',
    'Pérdida': 'Loss',
    'Utilidad': 'Profit',
    'Relación': 'Relationship',
    'Con': 'With',
    'Comparar ': 'Compare ',
    'Unidad para ': 'Unit for ',
    'Guardar clase': 'Save class',
    'Abriendo fuentes': 'Opening sources',
    ' fuentes revisadas': ' sources reviewed',
    'La próxima pregunta empieza aquí.': 'The next question starts here.',
    'Las consultas y las investigaciones quedarán guardadas en este espacio.': 'Queries and research will be saved in this space.',
    'Simulador: economía unitaria de Agility': 'Simulator: Agility unit economics',
    'Supuestos ilustrativos del S-4 de Agility Robotics.': 'Illustrative assumptions from the Agility Robotics S-4.',
    'Costo de materiales': 'Materials cost',
    'Ingreso por renta, año 1': 'Rental revenue, year 1',
    'Precio de venta': 'Sale price',
    'Costo propio de despliegue': 'Own deployment cost',
    'Costo propio de operación anual': 'Own annual operating cost',
    'Años de contrato': 'Contract years',
    'Efectivo año 1, renta': 'Year 1 cash, rental',
    'Efectivo año 1, venta': 'Year 1 cash, sale',
    'Repago de renta': 'Rental payback',
    '**Método.** sin dato': '**Method.** no data',
    ' veredictos clasificados': ' verdicts classified',
    'Veredicto: ': 'Verdict: ',
    'Seleccionar trabajo': 'Select job',
    'Archivo': 'Archive',
    'Ficha del trabajo': 'Job details',
    'Alcance y fuentes': 'Scope and sources',
    'sin repago': 'no payback',
    'Métodos para comprar tiempo': 'Methods to buy time',
    'Medida': 'Measure',
    '**Método.** ': '**Method.** ',
    'sin unidad': 'no unit',
    'No se pudo clasificar: ': 'Could not classify: ',
    'Muestra investigada. No representa todo el mercado.': 'Research sample. Does not represent the entire market.',
    'Descargar este resultado': 'Download this result',
    'Desde esta investigación': 'From this research',
    'Resumen anterior: usa «Actualizar el resumen» para limitarlo a la evidencia del trabajo.': 'Earlier summary: use "Update summary" to limit it to this job\'s evidence.',
    'La investigación está en curso. Puedes volver después: el resultado se guarda aquí.': 'Research is in progress. You can come back later: the result is saved here.',
    'Registro técnico y respuesta completa': 'Technical log and full response',
    'Rentabilidad de Universal Robots': 'Universal Robots profitability',
    'Cuentas anuales auditadas, registro danés, millones de coronas.': 'Audited annual accounts, Danish registry, millions of kroner.',
    'evidencias citadas': 'cited evidence records',
    'pasos previos': 'previous steps',
    'Actualizar el resumen': 'Update summary',
    'Vuelve a redactar usando la evidencia de este trabajo.': "Rewrite using this job's evidence.",
    'Recorrido de la conversación': 'Conversation history',
    'Este trabajo no pudo completarse. El registro técnico conserva el motivo.': 'This job could not be completed. The technical log keeps the reason.',
    'Versión guardada': 'Saved version',
    'Archivo de lecturas e intentos anteriores. No sustituye el resultado actual.': 'Archive of previous readings and attempts. Does not replace the current result.',
    'Motor: ': 'Engine: ',
    ' · Identificador: ': ' · ID: ',
    'sin registro': 'no log',
    'Regenerar resumen con su evidencia': 'Regenerate summary with its evidence',
    'Abrir este paso': 'Open this step',
    'Abrir evaluación y evidencia': 'Open evaluation and evidence',
    'Versiones del resumen (': 'Summary versions (',
    'Resultado neto': 'Net result',
    'Preparando resumen': 'Preparing summary',
    'No se pudo regenerar: ': 'Could not regenerate: ',
    'Pendiente': 'Pending',
    'En curso': 'In progress',
    'Respondido': 'Answered',
    'Descartado': 'Discarded',
    'Los pedidos del profe, su evidencia y la próxima respuesta.': "The professor's requests, their evidence and the next reply.",
    'Bandeja del asesor': 'Advisor inbox',
    'Filtrar por estado': 'Filter by status',
    'Estado del encargo': 'Request status',
    'Investigador de leads': 'Lead researcher',
    'Investigar seleccionadas': 'Research selected leads',
    'Actualizar encargo': 'Refresh request',
    '#### Respuesta para el profe': '#### Reply to the professor',
    'Redactor de respuesta': 'Reply writer',
    'Borrador editable': 'Editable draft',
    'El borrador se guarda al editarlo. Revísalo antes de enviarlo por chat.': 'The draft is saved as you edit it. Review it before sending it in chat.',
    'No hay encargos con este estado. Importa un chat con ingest-chat.': 'No requests with this status. Import a chat with ingest-chat.',
    'No hay leads nuevas extraídas de imágenes.': 'No new leads extracted from images.',
    '#### En la base': '#### In the database',
    'Redactar respuesta': 'Draft reply',
    'Seleccionar': 'Select',
    'Nombre': 'Name',
    'Descripción': 'Description',
    'Estado': 'Status',
    'Redactando con la evidencia del encargo': "Drafting with the request's evidence",
    'No se pudo redactar: ': 'Could not draft: ',
    'Documento: ': 'Document: ',
    'visión sobre cámaras ya instaladas': 'vision using existing cameras',
    'operación humana mientras no hay autonomía': 'human operation while autonomy is unavailable',
    'servicios sobre herramienta abierta': 'services built on an open tool',
    'Una idea, cuatro preguntas y la evidencia que permite juzgarla.': 'One idea, four questions and the evidence needed to judge it.',
    'Mesa de decisiones': 'Decision desk',
    'Idea en una frase': 'Idea in one sentence',
    'Redactor de evaluación': 'Evaluation writer',
    'Actualizar evaluaciones': 'Refresh evaluations',
    'Abrir evaluación': 'Open evaluation',
    'Lectura automática: interpretaciones del redactor. Las citas verificadas se abren por separado.': "Automatic reading: the writer's interpretations. Verified quotations open separately.",
    'Comparables': 'Comparables',
    'Método para comprar tiempo': 'Method to buy time',
    'Criterios para descartar': 'Criteria for rejecting the idea',
    'Prueba más barata': 'Cheapest test',
    'Lo que falta': 'What is missing',
    'Evaluaciones anteriores': 'Previous evaluations',
    'Aún no hay evaluaciones guardadas.': 'No saved evaluations yet.',
    'Sin método sustentado.': 'No supported method.',
    'Sin capa determinada; no se estima saturación.': 'No layer determined; crowding is not estimated.',
    'Hay advertencias que requieren revisión editorial.': 'There are warnings requiring editorial review.',
    'Pregunta': 'Question',
    'Respuesta': 'Answer',
    'Radar, capa ': 'Radar, layer ',
    'Advertencias y pasajes marcados': 'Warnings and flagged passages',
    'Idea': 'Idea',
    'Fecha': 'Date',
    'Evidencia: ': 'Evidence: ',
    'Evaluación fallida: ': 'Evaluation failed: ',
    'Detalle del error': 'Error details',
    'La evidencia [f': 'Evidence [f',
    '] ya no es visible. Reevalúa la idea.': '] is no longer visible. Evaluate the idea again.',
    'La investigación web requiere herramientas locales (claude, codex o agy).': 'Web research requires local tools (claude, codex or agy).',
    'Código de acceso': 'Access code',
    'Hola, ': 'Hello, ',
    ': te quedan ': ': you have ',
    'Qué vende cada empresa y dónde se acumulan las propuestas.': 'What each company sells and where proposals accumulate.',
    'Cohortes': 'Cohorts',
    'Cohorte': 'Cohort',
    'Capa': 'Layer',
    'Buscar empresa o descripción': 'Search company or description',
    'Las descripciones son texto de la lista publicada. Las capas de origen modelo son interpretaciones automáticas.': 'Descriptions come from the published list. Layers classified by a model are automatic interpretations.',
    'Entradas para investigar': 'Entries to research',
    'Investigador del radar': 'Radar researcher',
    'Investigar entradas seleccionadas': 'Research selected entries',
    'Corregir capa de': 'Correct layer for',
    'Capa corregida': 'Corrected layer',
    'Razón de la corrección': 'Reason for correction',
    'Guardar revisión': 'Save review',
    'Actualizar radar': 'Refresh radar',
    'Sin denominador: no hay entradas clasificadas de robótica.': 'No denominator: there are no classified robotics entries.',
    'Importa una cohorte con atlas radar-import. No hay listas cargadas.': 'Import a cohort with atlas radar-import. No lists are loaded.',
    'Entradas': 'Entries',
    '** vende un robot completo: ': '** sells a complete robot: ',
    ' entradas clasificadas de robótica. Se excluyen no robótica y sin clasificar.': ' classified robotics entries. Non-robotics and unclassified entries are excluded.',
    'Origen': 'Origin',
    'Razón': 'Reason',
    'Fuente': 'Source',
    'Lista': 'List',
    'Modelo': 'Model',
    'Abrir empresa': 'Open company',
    'Trabajo': 'Job',
    'Pedido': 'Request',
    'Fundó': 'Founded',
    'Cofundó': 'Cofounded',
    'Dirige': 'Leads',
    'Enseña en': 'Teaches at',
    'Investiga en': 'Researches at',
    'Invierte en': 'Invests in',
    'Consejo de': 'Board of',
    'Asesora': 'Advises',
    'Modera': 'Moderates',
    'Panelista en': 'Panelist at',
    'Estudió en': 'Studied at',
    'Trabajó en': 'Worked at',
    'Ver perfil': 'View profile',
    'Quién paga y quién espera': 'Who pays and who waits',
    'Empresas, personas y evidencia para entender quién convierte la robótica en negocio.': 'Companies, people and evidence to understand who turns robotics into business.',
    'Observatorio de robótica': 'Robotics observatory',
    'Pregunta al archivo': 'Ask the archive',
    'Explorar por segmento': 'Explore by segment',
    'Investigaciones recientes': 'Recent research',
    'Personas detrás de las empresas': 'People behind the companies',
    'Explorar personas →': 'Explore people →',
    'Personas que mueven la robótica': 'People moving robotics forward',
    'Fundadores, directivos e investigadores conectados con empresas y eventos.': 'Founders, executives and researchers connected with companies and events.',
    'Directorio de personas': 'People directory',
    'Filtrar por evento': 'Filter by event',
    'Todos los eventos': 'All events',
    'Una pregunta, con respuesta y citas': 'A question, with an answer and citations',
    'Preguntar al Atlas': 'Ask Atlas',
    'Todavía no hay investigaciones guardadas.': 'No saved research yet.',
    'Los perfiles aparecerán cuando se incorporen los participantes de la investigación.': 'Profiles will appear when research participants are added.',
    'Los perfiles se publicarán cuando sus datos y relaciones estén cargados.': 'Profiles will be published when their data and relationships are loaded.',
    'Directorio': 'Directory',
    'Todavía no hay personas en el archivo.': 'No people in the archive yet.',
    '← Volver a personas': '← Back to people',
    'Perfil de persona': 'Person profile',
    '#### Empresas que fundó o dirige': '#### Companies they founded or lead',
    '#### Evidencia de la persona': "#### Person's evidence",
    'cifras verificadas': 'verified figures',
    'Ver segmento →': 'View segment →',
    '¿Qué empresa tiene ingresos verificables?': 'Which company has verifiable revenue?',
    '#### Influencia': '#### Influence',
    'No hay empresas fundadas o dirigidas con relación documentada.': 'No companies with a documented founding or leadership relationship.',
    'Universidades y fondos': 'Universities and funds',
    'Eventos': 'Events',
    '#### Red de relaciones': '#### Relationship network',
    'Todavía no hay cifras verificadas para esta persona.': 'No verified figures for this person yet.',
    'Conclusión de las notas de investigación. Abajo, las cifras y fuentes que la sostienen.': 'Research conclusion. Below are the supporting figures and sources.',
    'La lectura espera evidencia verificada para mostrar todas sus cifras.': 'This reading awaits verified evidence to show all its figures.',
    'Buscando en la evidencia': 'Searching the evidence',
    'Abrir panorama →': 'Open overview →',
    'Completada': 'Completed',
    'Empresas fundadas': 'Companies founded',
    'Capital de sus empresas': 'Capital of their companies',
    'Cargo por documentar': 'Role not yet documented',
    'Afiliación por documentar': 'Affiliation not yet documented',
    ' empresas · ': ' companies · ',
    ' cifras verificadas · ': ' verified figures · ',
    ' pasan la rejilla': ' pass the grid',
    'Síntesis pendiente. Abre el segmento para revisar sus fuentes.': 'Synthesis pending. Open the segment to review its sources.',
    'No completada': 'Not completed',
    ' millones de dólares': ' million dollars',
    'No pasó la verificación (': 'Failed verification (',
    'Fuentes verificadas relacionadas (': 'Related verified sources (',
    'Sin ficha propia todavía: se conoce solo por esta relación.': 'No profile yet: known only through this relationship.',
    'Abrir empresa →': 'Open company →',
    'Resultado: ': 'Outcome: ',
    'Ver fuentes de la empresa': 'View company sources',
    'Completado': 'Completed',
    'No completado': 'Not completed',
    'Fundación': 'Founded',
    'Cierre': 'Closed',
    'Capital recaudado': 'Capital raised',
    'Última valuación': 'Latest valuation',
    'Precio de adquisición': 'Acquisition price',
    'Margen bruto': 'Gross margin',
    'Precio': 'Price',
    'Unidades vendidas': 'Units sold',
    'Unidades desplegadas': 'Units deployed',
    'Personal': 'Staff',
    'Años hasta el primer cliente': 'Years to first customer',
    'Tamaño de mercado': 'Market size',
    'Crecimiento anual del mercado': 'Annual market growth',
    'Exactitud del modelo': 'Model accuracy',
    'Exactitud': 'Accuracy',
    'Precisión': 'Precision',
    'Tiempo hasta el modelo': 'Time to model',
    'Validación inicial': 'Initial validation',
    'Reducción del tiempo hasta el modelo': 'Reduction in time to model',
    'Proyectos por plan': 'Projects by plan',
    'Opciones de despliegue': 'Deployment options',
    'Alcance de la plataforma': 'Platform scope',
    'Ciclo de vida del modelo': 'Model lifecycle',
    'Aplicaciones': 'Applications',
    'Clientes': 'Customers',
    'Velocidad de etiquetado': 'Labeling speed',
    'Captura de datos': 'Data capture',
    'Disponibilidad comprometida': 'Committed availability',
    'Capital obtenido en la salida a bolsa': 'Capital raised at IPO',
    'Pérdida neta': 'Net loss',
    'Pérdida neta acumulada': 'Cumulative net loss',
    'Porcentaje de ingresos por humanoides': 'Humanoid share of revenue',
    'Porcentaje de clientes de investigación en humanoides': "Research customers' share in humanoids",
    'Índice h': 'h-index',
    'Citas académicas': 'Academic citations',
    'Publicaciones': 'Publications',
    'Financiamiento público': 'Public funding',
    'Utilidad neta': 'Net income',
    'Empresas en la cartera': 'Portfolio companies',
    'Años en el JPL': 'Years at JPL',
    'Premio': 'Prize',
    'Cargo en la NASA': 'Role at NASA',
    'Cargo en Texas A&M': 'Role at Texas A&M',
    'Años de experiencia en inversión': 'Years of investment experience',
    'millones de dólares': 'million dollars',
    'millones de yuanes': 'million yuan',
    'millones de wones': 'million won',
    'millones de euros': 'million euros',
    'millones de dólares de Hong Kong': 'million Hong Kong dollars',
    'millones de francos suizos': 'million Swiss francs',
    'pesos mexicanos': 'Mexican pesos',
    'dólares': 'dollars',
    'año': 'year',
    'años': 'years',
    'reales brasileños': 'Brazilian reais',
    'dólares por despliegue de 12 meses': 'dollars per 12-month deployment',
    'año de inicio': 'start year',
    'días': 'days',
    'máquinas': 'machines',
    'duraznos por minuto': 'peaches per minute',
    'Sin fecha': 'No date',
    'Consulta': 'Query',
    ' empresas <i>·</i> ': ' companies <i>·</i> ',
    'Investigación': 'Research',
    'Evaluación de idea': 'Idea evaluation',
    'plazo': 'time to self-support',
    'venta repetida': 'repeated sale',
    'sustituto': 'substitute',
    'margen': 'margin',
    'derivada': 'derived',
    'entregable': 'research notes',
    'empresa': 'company',
    'empresas': 'companies',
    'personas': 'people',
    'segmentos': 'segments',
    'investigaciones': 'investigations',
    'cifras': 'figures',
    ' cifras': ' figures',
    'pendiente': 'pending',
    'aprobada': 'approved',
    'rechazada': 'rejected',
    'mes ': 'month ',
    ' consultas': ' queries',
    '**Personas.** ': '**People.** ',
    '**Modelo de negocio.** ': '**Business model.** ',
    'Visión computacional': 'Computer vision',
    'Cuadrúpedos': 'Quadrupeds',
    'Humanoides': 'Humanoids',
    'Inspección y campo': 'Inspection and field work',
    'Componentes': 'Components',
    'Software para robots': 'Robot software',
    'Defensa': 'Defense',
    'Conducción autónoma': 'Autonomous driving',
    'Sensores y lidar': 'Sensors and lidar',
    'Brazos colaborativos': 'Collaborative arms',
    'Robótica de consumo': 'Consumer robotics',
    'Logística y almacén': 'Logistics and warehousing',
    'Herramientas para robótica': 'Robotics tools',
    'Prótesis robóticas': 'Robotic prosthetics',
    'robot completo': 'complete robot',
    'Robot completo': 'Complete robot',
    'Componentes y subsistemas': 'Components and subsystems',
    'No robótica': 'Non-robotics',
    'Sin clasificar': 'Unclassified',
    'Producto': 'Product',
    'Precio USD': 'Price USD',
    'Notas': 'Notes',
    'Núm': 'No.',
    'Método': 'Method',
    'Qué pide': 'Requirements',
    'Pide capital': 'Requires capital',
    'Casos': 'Cases',
    'sí': 'yes',
    'no': 'no',
    'Mes': 'Month',
    'Rentar': 'Rent',
    'Comprar': 'Buy',
    'Efectivo acumulado por robot, USD': 'Cumulative cash per robot, USD',
    'Demasiados intentos con códigos no válidos. La entrada de códigos está bloqueada por ahora; la base se puede consultar libremente.': 'Too many invalid code attempts. Code entry is locked for now; the database can still be browsed freely.',
    'Las consultas con modelo requieren un código de acceso. La base se puede consultar libremente.': 'Model queries require an access code. You can browse the database freely.',
    'Este código ha agotado sus consultas.': 'This code has used all its queries.',
    'Se alcanzó el límite diario de consultas. Intenta mañana.': 'The daily query limit was reached. Try again tomorrow.',
    'Datos': 'Data',
    'Modelos': 'Models',
    'Servicio': 'Service',
    'de': 'of',
    'mil': 'thousand',
    '**Modelo.** ': '**Model.** ',
    '  \n**Sustituto.** ': '  \n**Substitute.** ',
    '  \n**Margen.** ': '  \n**Margin.** ',
    '  \n**Veredicto.** ': '  \n**Verdict.** ',
    ' entradas. ': ' entries. ',
    'semanas': 'weeks',
    'proyectos': 'projects',
    'clientes': 'customers',
    'citas': 'citations',
    'yuanes': 'yuan',
    'wones': 'won',
    'veces': 'times',
    'Esta función necesita un modelo; en la versión en línea no está configurado': 'This feature needs a model; none is configured in the online version',
    ' evidencias': ' evidence records',
    ' personas': ' people',
    ' de ': ' of ',
    ' [Fuente](': ' [Source](',
    'entradas': 'entries',
    'datos': 'data',
    'estado': 'status',
}

DATA_PATH = Path(__file__).resolve().parents[1] / 'data/translations_en.json'


_FORMAT_LANGUAGE = ContextVar('atlas_format_language', default=None)


def language():
    """Return the session language, defaulting to English outside the UI too."""
    return _FORMAT_LANGUAGE.get() or st.session_state.get('lang', 'en')


def language_selector():
    """Initialize once from the URL, then persist changes in the session and URL."""
    if 'lang' not in st.session_state:
        st.session_state['lang'] = 'es' if st.query_params.get('lang') == 'es' else 'en'
    st.sidebar.selectbox('Language / Idioma', ['en', 'es'],
                         format_func=lambda code: 'English' if code == 'en' else 'Español', key='lang')
    st.query_params['lang'] = st.session_state['lang']


def t(key_or_spanish_text):
    """Translate a UI label without changing internal widget or database values."""
    if not isinstance(key_or_spanish_text, str):
        return key_or_spanish_text
    if language() == 'es':
        return CODE_LABELS_ES.get(key_or_spanish_text, key_or_spanish_text)
    return CODE_LABELS_EN.get(key_or_spanish_text, TRANSLATIONS.get(key_or_spanish_text, key_or_spanish_text))


@lru_cache(maxsize=8)
def _load_overlay(path, mtime):
    try:
        result = json.loads(Path(path).read_text(encoding='utf-8'))
        return result if isinstance(result, dict) else {}
    except (OSError, ValueError):
        return {}


def load_translations(path=None):
    path = Path(path or DATA_PATH)
    try:
        mtime = path.stat().st_mtime_ns
    except OSError:
        return {}
    return _load_overlay(str(path), mtime)


DOCUMENT_LABELS_EN = [
    ('# Evaluación de idea', '# Idea evaluation'),
    ('Lectura automática. Las interpretaciones siguientes requieren revisión; las citas se muestran aparte.',
     'Automatic reading. The interpretations below need review; verified quotations are shown separately.'),
    ('## Veredicto: ', '## Verdict: '),
    ('| Pregunta | Respuesta | Clase | Evidencia |', '| Question | Answer | Class | Evidence |'),
    ('| Plazo |', '| Time to self-support |'), ('| Venta repetida |', '| Repeated sale |'),
    ('| Sustituto |', '| Substitute |'), ('| Margen |', '| Margin |'),
    ('| Empresa | Time to self-support | Repeated sale | Substitute | Margin | Veredicto | Clase |',
     '| Company | Time | Repeated sale | Substitute | Margin | Verdict | Class |'),
    ('## Método para comprar tiempo', '## Method to buy time'), ('Sin método sustentado.', 'No supported method.'),
    ('## Criterios para descartar', '## Criteria for rejecting the idea'), ('## Prueba más barata', '## Cheapest test'),
    ('## Saturación del radar', '## Radar crowding'), (' entradas.', ' entries.'),
    ('## Lo que todavía falta', '## What is still missing'), ('## Lo que falta', '## What is missing'),
    ('## Citas verificadas', '## Verified quotations'), ('## Fuentes', '## Sources'),
    ('## Revisión editorial', '## Editorial review'), ('## Rejilla', '## Grid'),
    ('## Observaciones y conclusiones', '## Observations and conclusions'), ('## Preguntas abiertas', '## Open questions'),
    ('Los siguientes pasajes requieren revisión antes de entregar este documento:',
     'The following passages need review before this document is delivered:'),
    ('Nuño, Gustavo. Notas de investigación internas de la estancia, no públicas.', 'Nuño, Gustavo. Internal research notes, not public.'),
    ('Material de trabajo de la estancia, ', 'Internship working material, '),
    ('Algunas cifras de ', 'Some figures from '),
    (' provienen de declaraciones de la propia empresa o de prensa y no tienen verificación independiente.',
     ' come from company statements or the press and have no independent verification.'),
    ('sin dato', 'no data'),
]


def localize_document(text, lang):
    """English headings and fixed phrases for generated Markdown; model prose is already written in the page language."""
    if lang != 'en':
        return text
    for es, en in DOCUMENT_LABELS_EN:
        text = text.replace(es, en)
    return re.sub(r'^## Parte (\d+)\. ', r'## Part \1. ', text, flags=re.M)


def english_text(text):
    """English rendering of authored database prose, whatever the interface language; empty when none is stored."""
    if not isinstance(text, str) or not text.strip():
        return ''
    return load_translations().get(hashlib.sha1(text.strip().encode()).hexdigest()[:16], '')


def tr_data(text):
    """Overlay authored database prose. Source quotations and URLs bypass this helper."""
    if isinstance(text, str) and text in CODE_LABELS_EN:
        return t(text)
    if not isinstance(text, str) or language() == 'es':
        return text
    key = hashlib.sha1(text.strip().encode()).hexdigest()[:16]
    return load_translations().get(key, text)


def display_frame(frame):
    """Localize display copies while preserving raw data used for filtering and styling."""
    from pandas.io.formats.style import Styler
    styled = isinstance(frame, Styler)
    data = frame.data if styled else frame
    if not hasattr(data, 'columns'):
        return frame
    protected = {'quote', 'url', 'source_url', 'Fuente', 'Nombre', 'Empresa', 'Con', 'name'}
    columns = [c for c in data.columns if c not in protected]
    if styled:
        return frame.format(lambda value: t(tr_data(value)), subset=columns).relabel_index([t(c) for c in data.columns], axis=1)
    result = data.copy()
    for column in columns:
        result[column] = result[column].map(lambda value: t(tr_data(value)))
    return result.rename(columns=t)


def quote_text(quote):
    """A source quotation in quotation marks; an English rendering of a foreign-language quote is marked as such."""
    shown = tr_data(quote)
    return f'“{shown}” (translated)' if isinstance(quote, str) and shown != quote else f'“{quote}”'


def styled_frame(frame, colors, subset, default='#ffffff'):
    """Translated copy of a frame, colored by its raw coded values (Streamlit ignores Styler relabels)."""
    shown = display_frame(frame)
    raw = frame.rename(columns=t)
    return shown.style.apply(lambda col: ['background-color: ' + colors.get(v, default) for v in raw[col.name]],
                             subset=[t(c) for c in subset])


def display_figure(figure):
    """Translate chart titles and legends without changing plotted values."""
    for axis in ('xaxis', 'yaxis'):
        item = getattr(figure.layout, axis, None)
        if item and item.title.text:
            item.title.text = t(item.title.text)
    if figure.layout.legend.title.text:
        figure.layout.legend.title.text = t(figure.layout.legend.title.text)
    for trace in figure.data:
        if trace.name:
            trace.name = t(trace.name)
        if trace.hovertemplate:
            for source, target in sorted(TRANSLATIONS.items(), key=lambda pair: -len(pair[0])):
                if source and language() == 'en':
                    trace.hovertemplate = trace.hovertemplate.replace(source + '=', target + '=')
                    trace.hovertemplate = trace.hovertemplate.replace('=' + source + '<', '=' + target + '<')
    return figure


def model_language(prompt, lang):
    """Change prose language while keeping schema keys and enum values stable."""
    if lang == 'en':
        prompt = prompt.replace('en español', 'in English', 1).replace('"no hay dato en la base"', '"there is no data in the database"')
    return prompt + ('\nWrite all free-text answers in English.' if lang == 'en' else
                     '\nEscribe todas las respuestas de texto libre en español.') + \
        ' Keep schema keys, identifiers, verbatim source quotations and enum values unchanged.'


def localized_format(formatter=t):
    """Bind widget labels to the render language, including outside Streamlit's script thread."""
    lang = language()
    def format_value(value):
        token = _FORMAT_LANGUAGE.set(lang)
        try:
            return t(formatter(value))
        finally:
            _FORMAT_LANGUAGE.reset(token)
    return format_value
