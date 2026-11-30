"""Closed research schemas compatible with strict structured output.

Unknown scalar values use null; collections use empty arrays. All object keys
are required by the transport, without requiring invented research values.
"""


def obj(properties):
    return {'type': 'object', 'properties': properties,
            'required': list(properties), 'additionalProperties': False}


def array(items):
    return {'type': 'array', 'items': items}


TEXT = {'type': 'string'}
OPTIONAL_TEXT = {'type': ['string', 'null']}
NUMBER = {'type': ['number', 'null']}
SOURCE = {key: OPTIONAL_TEXT for key in
          ('id', 'unit', 'as_of', 'layer', 'claim', 'url', 'quote', 'publisher', 'published', 'derivation')}
FACT = obj({**SOURCE, 'field': TEXT, 'value': {'type': ['number', 'string', 'null']},
            'usd_value': NUMBER})
COMPANY = obj({
    'name': TEXT,
    **{key: OPTIONAL_TEXT for key in ('segment', 'country', 'status', 'outcome', 'who_pays',
                                     'business_model', 'notes')},
    'founded_year': {'type': ['integer', 'null']},
    'aliases': array(TEXT),
    'products': array(obj({'name': TEXT, 'price_usd': NUMBER,
                           'price_fact_id': OPTIONAL_TEXT, 'notes': OPTIONAL_TEXT})),
    'grid': obj({key: OPTIONAL_TEXT for key in
                 ('q1_plazo', 'q2_venta_repetida', 'q3_sustituto', 'q4_margen', 'verdict', 'verdict_class')}),
    'method_ids': array({'type': ['integer', 'string']}),
    'facts': array(FACT),
    'relations': array(obj({'type': TEXT, 'target': TEXT, 'fact_id': OPTIONAL_TEXT})),
})
PERSON = obj({
    'name': TEXT,
    **{key: OPTIONAL_TEXT for key in ('country', 'role', 'affiliation', 'bio', 'influence', 'notes')},
    'aliases': array(TEXT),
    'facts': array(FACT),
    'relations': array(obj({'type': TEXT, 'target': TEXT, 'target_kind': OPTIONAL_TEXT,
                            'fact_id': OPTIONAL_TEXT})),
})
PLAN_SCHEMA = obj({'segment': TEXT, 'entities': array(TEXT), 'questions': array(TEXT)})
BATCH_SCHEMA = obj({
    'batch': OPTIONAL_TEXT, 'researched_at': OPTIONAL_TEXT,
    'segment_label': OPTIONAL_TEXT, 'summary': OPTIONAL_TEXT,
    'companies': array(COMPANY), 'people': array(PERSON), 'segment_facts': array(FACT),
    'voices': array(obj({key: OPTIONAL_TEXT for key in
                         ('id', 'entity', 'segment', 'layer', 'stance', 'claim', 'url',
                          'quote', 'publisher', 'published')})),
    'gaps': array(TEXT),
})

ANALYSIS_SCHEMA = obj({
    'title': TEXT, 'deck': TEXT, 'opening': array(TEXT),
    'parts': array(obj({'heading': TEXT, 'paragraphs': array(TEXT)})),
    'grid_rows': array(obj({key: TEXT for key in
        ('company', 'plazo', 'venta_repetida', 'sustituto', 'margen', 'veredicto', 'verdict_class')})),
    'lessons': array(obj({'lesson': TEXT, 'evidence': TEXT})),
    'missing': array(TEXT), 'questions': array(TEXT),
    'cited_fact_ids': array({'type': 'integer'}),
})
ANALYSIS_SCHEMA['properties']['opening'].update(minItems=2, maxItems=2)
ANALYSIS_SCHEMA['properties']['parts'].update(minItems=3, maxItems=6)
# A fresh dict: TEXT is shared by every text field, and mutating it would put this enum on all of them.
ANALYSIS_SCHEMA['properties']['grid_rows']['items']['properties']['verdict_class'] = {
    'type': 'string', 'enum': ['pasa', 'parcial', 'no pasa', 'sin base']}

# Evaluation schemas own every mutable leaf, including enum fields.
EVALUATION_CLASSES = ['pasa', 'parcial', 'no pasa', 'sin base']
QUESTION_KEYS = ('plazo', 'venta_repetida', 'sustituto', 'margen')


def evaluation_class():
    return {'type': 'string', 'enum': list(EVALUATION_CLASSES)}


def fact_ids():
    return array({'type': 'integer'})


EVALUATION_SCHEMA = obj({
    'idea_restated': {'type': 'string'},
    'questions': obj({key: obj({'answer': {'type': 'string'}, 'verdict_class': evaluation_class(),
                                'fact_ids': fact_ids()}) for key in QUESTION_KEYS}),
    'comparables': array(obj({**{key: {'type': 'string'} for key in
                                ('name', 'why_comparable', 'what_happened', 'lesson')},
                              'fact_ids': fact_ids()})),
    'time_method': {'anyOf': [obj({'id': {'type': 'string'}, 'why': {'type': 'string'}}), {'type': 'null'}]},
    'kill_criteria': {**array({'type': 'string'}), 'minItems': 3, 'maxItems': 3},
    'cheapest_test': {**array({'type': 'string'}), 'minItems': 1},
    'crowding': obj({'layer': {'type': 'string', 'enum': ['robot_completo', 'componentes', 'datos',
                    'modelos', 'software', 'servicio', 'no_robotica', 'sin_clasificar']},
                     'count': {'type': 'integer'}, 'names': array({'type': 'string'})}),
    'verdict_class': evaluation_class(), 'verdict': {'type': 'string'},
    'cited_fact_ids': fact_ids(), 'missing': array({'type': 'string'}),
})
