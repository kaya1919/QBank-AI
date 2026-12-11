import re,logging,json


_RENDERING_SYNTAX = re.compile(r"\$|```|\*\*|##|`|[✅✓❌⚠️📌⚡]")


def contains_rendering_syntax(value):
    r"""Return True for disallowed markup while permitting \(...\) inline math."""
    return bool(_RENDERING_SYNTAX.search(str(value or "")))


def mcq_contains_rendering_syntax(item):
    fields = [item.get("question"), item.get("correct_answer"), item.get("explanation")]
    fields.extend(item.get("options") or [])
    return any(contains_rendering_syntax(value) for value in fields)


def escape_invalid_json_escapes(json_string):
    """
    Escape invalid backslashes inside JSON strings, especially LaTeX like \\cdot.
    Keeps valid JSON escapes unchanged.
    """
    # A model frequently writes LaTeX as `\text`, `\frac`, or `\times`
    # instead of JSON-escaped `\\text`, `\\frac`, or `\\times`.  Their
    # first letters overlap with JSON's valid b/f/n/r/t escapes, so protect
    # letter-led LaTeX commands before the character-level repair below.
    json_string = re.sub(r"\\([bfnrt])(?=[A-Za-z])", r"\\\\\1", json_string)

    valid_simple_escapes = {'"', "\\", "/", "b", "f", "n", "r", "t"}
    hex_chars = set("0123456789abcdefABCDEF")
    result = []
    in_string = False
    escaped = False
    i = 0

    while i < len(json_string):
        char = json_string[i]

        if not in_string:
            result.append(char)
            if char == '"':
                in_string = True
            i += 1
            continue

        if escaped:
            if char in valid_simple_escapes:
                result.append(char)
                escaped = False
                i += 1
                continue

            if char == "u":
                unicode_digits = json_string[i + 1 : i + 5]
                if len(unicode_digits) == 4 and all(c in hex_chars for c in unicode_digits):
                    result.append(char)
                    escaped = False
                    i += 1
                    continue

            result.append("\\")
            result.append(char)
            escaped = False
            i += 1
            continue

        if char == "\\":
            result.append(char)
            escaped = True
            i += 1
            continue

        result.append(char)
        if char == '"':
            in_string = False
        i += 1

    if escaped:
        result.append("\\")

    return "".join(result)


def format_json(string):
  """ Cuts a text at end of string untill }   So that valid json format can be obtained"""
  print("formating_json")
  try:
    string = re.sub(r',\s*(\]|\})', r'\1', string)

    # Find the last occurrence of '}'
    last_brace_index = string.rfind('}')

    # Slice the string to keep everything up to and including the last '}'
    if last_brace_index != -1:
        string = string[:last_brace_index + 1]

    string=fix_missing_commas(string)


    string= string + "]"
    return string
  except Exception as e:
        logging.error(f"Error Formating json: {e}")
        return None
  
def fix_missing_commas(json_string):
    """ Add missing commas in between json elements"""
    try:
        # Add a comma before each new entry (line) that starts with a '{' and is not preceded by a comma or bracket
        fixed_string = re.sub(r'(?<=[^,\[{])\n\s*{', ',\n{', json_string)
        return fixed_string
    except Exception as e:
        logging.error(f"Error fix_missing_commas: {e}")
        return json_string
    
def format_results(results):
    try:
        # Combine all data and tokens from the parallel calls
        all_data = []
        total_input_tokens = 0
        total_output_tokens = 0
        total_tokens_sum = 0
        total_questions = 0

        for result in results:
            data, tokens, count = result
            print(tokens)
            if data:
                all_data.extend(data)  # Combine all data into all_data list

            total_questions += count
            # Instead of adding specific token values, collect all tokens
            # Accumulate tokens from each call
            # Check if 'tokens' is a list or a single dictionary
            total_input_tokens += tokens.get("input_tokens", 0)
            total_output_tokens += tokens.get("output_tokens", 0)
            total_tokens_sum += tokens.get("total_tokens", 0)

        
        # Create dictionary to send to API
        total_tokens = {
            "total_input_tokens": total_input_tokens,
            "total_output_tokens": total_output_tokens,
            "total_tokens": total_tokens_sum }
        return all_data,total_tokens,total_questions
    except Exception as e:
        print(f"Error occurred: {e}")
        return None
    

# Add generation_tokens and QC_tokens
def calculate_total_tokens(generation_tokens, QC_tokens):
    try:
        total_tokens = {
            'input_tokens': generation_tokens['input_tokens'] + QC_tokens['input_tokens'],
            'output_tokens': generation_tokens['output_tokens'] + QC_tokens['output_tokens'],
            'total_tokens': generation_tokens['total_tokens'] + QC_tokens['total_tokens']
        }
        return total_tokens
    except Exception as e:
        print(f"Error occurred at calculate_total_tokens: {e}")
        total_tokens = {'total_input_tokens': 0,'total_output_tokens': 0,'total_tokens': 0}
        return total_tokens


def remove_extra_commas(json_string):
    """
    Removes extra commas (,,) from a JSON string.

    Args:
        json_string (str): The JSON string with potential extra commas.

    Returns:
        str: A corrected JSON string without extra commas.
    """
    try:
        # Replace occurrences of double commas with a single comma
        while ',,' in json_string:
            json_string = json_string.replace(',,', ',')
        
        return json_string

    except json.JSONDecodeError as e:
        return f"Invalid JSON format: {e}"


def clean_json_data(raw_data):
    """
    Cleans raw JSON-like string data to fix common errors such as trailing commas,
    multiple commas, and invalid escape sequences.
    """
    try:
        # Remove all instances of ",," with ","
        cleaned_data = re.sub(r",\s*,", ",", raw_data)

        # Remove any trailing commas before closing braces/brackets
        cleaned_data = re.sub(r",\s*([\}\]])", r"\1", cleaned_data)

        cleaned_data = escape_invalid_json_escapes(cleaned_data)
        return cleaned_data
    except Exception as e:
        logging.error(f"Error during cleaning JSON data: {e}")
        raise
    

def parse_json(output: str) -> dict:
    """
    Parses the JSON output and applies cleaning if necessary.
    Raises an error if parsing fails after cleaning.
    """
    if not isinstance(output, str):
        return output

    def decode_fragment(text):
        """Decode the outer JSON value, ignoring only prose before/after it."""
        text = text.replace("```json", "").replace("```", "")
        decoder = json.JSONDecoder(strict=False)
        start_match = re.search(r"[\\[{]", text)
        if start_match:
            value, _end = decoder.raw_decode(text[start_match.start():])
            if isinstance(value, (list, dict)):
                return value
        raise json.JSONDecodeError("No JSON object or array found", text, 0)

    try:
        return decode_fragment(output)
    except json.JSONDecodeError as e:
        # Unescaped LaTeX is a routine model-formatting issue; clean it before
        # parsing rather than surfacing a misleading application warning.
        logging.debug(f"Initial JSON parsing failed: {e}")
        logging.debug(f"Attempting to clean JSON output: {output}")

        try:
            cleaned_output = clean_json_data(output)
            return decode_fragment(cleaned_output)
        except json.JSONDecodeError as clean_err:
            logging.error(f"Failed to parse JSON after cleaning: {clean_err}")
            logging.debug(f"Final output after cleaning attempt: {cleaned_output}")
            raise ValueError("Failed to parse JSON even after cleaning") from clean_err


def recover_complete_json_objects(raw_text):
    """Return complete object entries from an output-truncated JSON array."""
    text_value = str(raw_text or "").replace("```json", "").replace("```", "")
    array_start = text_value.find("[")
    if array_start == -1:
        return []

    candidates = [text_value, clean_json_data(text_value)]
    for candidate in candidates:
        decoder = json.JSONDecoder(strict=False)
        position = candidate.find("[", array_start) + 1
        recovered = []
        while position > 0 and position < len(candidate):
            while position < len(candidate) and candidate[position] in " \t\r\n,":
                position += 1
            if position >= len(candidate) or candidate[position] == "]":
                break
            try:
                value, end = decoder.raw_decode(candidate[position:])
            except json.JSONDecodeError:
                break
            if not isinstance(value, dict):
                break
            recovered.append(value)
            position += end
        if recovered:
            return recovered
    return []


