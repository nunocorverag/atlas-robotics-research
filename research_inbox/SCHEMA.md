# Research inbox format

Every file `research_inbox/<batch>.json` is one research batch. The atlas importer reads them all.
Text fields (who_pays, grid answers, notes, summaries) are written in **Spanish**; keys, enums and
quotes stay as they are. Quotes are **verbatim** from the page (original language), short (under 300
characters), and must contain the number when the fact is numeric. Never use em or en dashes in the
Spanish text.

```json
{
  "batch": "quadrupeds_west",
  "researched_at": "2026-09-24",
  "segment_label": "Cuadrúpedos",
  "summary": "3 to 6 sentences in Spanish: what this batch shows about who pays and who waits.",
  "companies": [
    {
      "name": "ANYbotics",
      "aliases": ["ANYbotics AG"],
      "segment": "cuadrupedos",
      "country": "Suiza",
      "founded_year": 2016,
      "status": "privada",
      "outcome": "abierta",
      "who_pays": "Operadores de plantas industriales que pagan por inspección",
      "business_model": "Venta de robot más suscripción de software",
      "products": [
        {"name": "ANYmal D", "price_usd": null, "price_fact_id": null, "notes": "Precio no publicado"}
      ],
      "grid": {
        "q1_plazo": "Cuánto plazo exige la unidad antes de dejar de exigirlo, con la cifra si existe.",
        "q2_venta_repetida": "Si la venta que cierra el plazo se repite, y por qué.",
        "q3_sustituto": "Contra qué sustituto compite (humano, dron, cámara fija, otro robot) y a qué precio.",
        "q4_margen": "Si lo que deja cada venta repetida alcanza a pagar la estructura. Sin dato si falta margen o costo de estructura.",
        "verdict": "Una frase: pasa o no pasa la rejilla, y por qué. null si no hay base."
      },
      "method_ids": [1],
      "facts": [
        {
          "id": "anybotics_f1",
          "field": "capital_raised_musd",
          "value": 50,
          "unit": "MUSD",
          "as_of": "2023-05",
          "layer": "empresa",
          "claim": "Levantó 50 millones de dólares en su serie B",
          "url": "https://...",
          "quote": "ANYbotics ... raises $50 million ...",
          "publisher": "ANYbotics press release",
          "published": "2023-05-04"
        }
      ],
      "relations": [
        {"type": "adquirida_por", "target": "LIG Nex1", "fact_id": "ghost_f3"}
      ],
      "notes": "Lo que no cabe arriba, en español."
    }
  ],
  "segment_facts": [
    {"id": "seg_f1", "field": "market_size_musd", "value": 0, "unit": "MUSD", "as_of": "2025",
     "layer": "analista", "claim": "...", "url": "...", "quote": "...", "publisher": "...", "published": "..."}
  ],
  "voices": [
    {"id": "voice_1", "entity": "Unitree", "layer": "operador", "stance": "critica",
     "claim": "Resumen en español de lo que dice quien lo opera o lo analiza",
     "url": "...", "quote": "...", "publisher": "Reddit r/robotics", "published": "2025-11-02"}
  ],
  "gaps": ["Lo que se buscó y no se encontró, en español. Un blanco honesto vale más que una cifra dudosa."]
}
```

## Enums

- `segment`: vision computacional, cuadrupedos, humanoides, inspeccion y campo, componentes, software para robots, conduccion autonoma, sensores y lidar, brazos colaborativos, robotica de consumo, logistica y almacen, herramientas para robotica, protesis roboticas, defensa.
- `status`: privada, publica, adquirida, cerrada, division (unit inside a larger company).
- `outcome`: sostenida (profitable or self-sustaining), abierta (still burning, undecided), adquirida, cerrada.
- `layer` (where the claim comes from, never mixed):
  - `registro`: audited filings, prospectus, official registries, court or government records.
  - `empresa`: the company's own press releases, site, interviews with its executives.
  - `prensa`: independent journalism reporting a figure.
  - `analista`: financial or market analysts, research firms, banks.
  - `operador`: people who operate, buy or test the robots (users, integrators, forums, reviews).
- `method_ids`: from the 8 documented ways to buy time. 1 a customer who pays a lot in low volume while the product matures; 2 an owner with deep pockets; 3 a price lowered on purpose to buy volume; 4 selling the wait packaged, charging per result; 5 buying the customer; 6 non dilutive money; 7 services that fund the product; 8 selling the tool to whoever is waiting. Use "false" for going public before having a product.

## Standard numeric fields

founded_year, end_year, capital_raised_musd, last_valuation_musd, acquisition_price_musd,
revenue_musd, net_income_musd, gross_margin_pct, units_sold, units_deployed, unit_price_usd,
employees, years_to_first_paying_customer, gov_funding_musd, market_size_musd, market_cagr_pct,
bom_cost_usd, component_price_usd. Other fields are allowed; use snake_case with the unit as suffix.
Currencies other than USD: keep the original value in `value` with `unit` like "MCNY" or "MCHF" and
add `usd_value` if the source gives it; do not convert yourself.

## People

A batch may also carry `people`: researchers, founders, investors. They become entities of kind
`person`, linked to companies, universities and funds through relations. Companies they founded go in
`companies` as usual (with their facts), so the network and the money stay connected.

```json
"people": [
  {
    "name": "Henrik I. Christensen",
    "aliases": ["Henrik Christensen"],
    "country": "Estados Unidos",
    "role": "Profesor y director del Contextual Robotics Institute",
    "affiliation": "UC San Diego",
    "bio": "2 to 4 sentences in Spanish: trajectory, what he built, what he is known for.",
    "influence": "2 to 4 sentences in Spanish: concrete, sourced channels of influence (companies founded, roadmaps written, funds, boards, students, policy). No adjectives without evidence.",
    "facts": [ {"id": "hc_f1", "field": "h_index", "value": 0, "unit": "indice", "layer": "registro", "claim": "...", "url": "...", "quote": "..."} ],
    "relations": [
      {"type": "cofundo", "target": "Robust AI", "target_kind": "company", "fact_id": "hc_f2"},
      {"type": "profesor_en", "target": "UC San Diego", "target_kind": "actor"},
      {"type": "modera", "target": "IROS 2026 Start-ups and Entrepreneurship", "target_kind": "event"}
    ]
  }
]
```

Relation types for people: fundo, cofundo, dirige, profesor_en, investiga_en, invierte_en,
consejo_de, asesora, modera, panelista_en, alumno_de, trabajo_en. `target_kind`: company, person,
actor (university, fund, government) or event. Useful person facts: h_index, citations, papers,
companies_founded, capital_raised_by_companies_musd, students_graduated, awards. Every number needs a
URL and verbatim quote, as everywhere else.
