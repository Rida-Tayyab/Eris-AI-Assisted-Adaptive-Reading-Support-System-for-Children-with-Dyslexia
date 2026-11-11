# ERIS Passage Library

Each passage has four fields:

- `passage_id`: unique ID, for example PASS_001
- `passage_level`: one of developing_decoder, developing_reader, growing_fluency, independent_reader
- `title`: short title
- `text`: the exact passage text

Example:

{
  "passage_id": "PASS_001",
  "passage_level": "developing_reader",
  "title": "A Sunny Morning",
  "text": "One sunny morning, Lily went to the garden."
}

Emerging Decoder is not included for now. See `passage_schema.json` for the rules.