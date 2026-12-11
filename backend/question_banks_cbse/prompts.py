"""Compact prompts used by the CBSE question-bank generation pipeline."""


normal_generation_template = r"""Generate exactly {No} original CBSE/NEET foundation-level single-correct MCQs about {topic} at {difficulty} difficulty.
Use only the supplied source material for concepts, but make every question fully standalone. Return a JSON array and nothing else.
Each object must contain exactly these fields:
question, options, correct_answer, explanation, cognitive_level, question_type, estimated_time, concepts.
The required shape is [{{"question":"...","options":["option 1","option 2","option 3","option 4"],"correct_answer":"one exact option","explanation":"...","cognitive_level":"...","question_type":"single_correct_answer","estimated_time":1,"concepts":["..."]}}]. Do not use A, B, C, or D as field names.
Rules:
- Never refer to a PDF, page number, paragraph number, line number, section number, chunk, source, "the passage above", or any internal document location. Make the question self-contained by naming the characters, event, detail, or context needed.
- Do not write "the text says", "the text explains", "according to the text", "the passage states", or similar source-narration wording in the question, options, or explanation. State the lesson fact directly. Use the lesson name only when context is absolutely necessary.
- You may use graph concepts, but convert graphical information into explicit numerical or verbal data inside the question.
- New numerical values are allowed when they are physically reasonable and all calculations remain consistent.
- Independently solve every question before returning it. There must be exactly four unique options and exactly one correct option. correct_answer must exactly equal that option. If the calculated answer is absent, regenerate the question; never choose the closest option or invent an assumption.
- Every output item must assess a different learning objective. Do not ask the same fact, relationship, process, conclusion, component function, calculation setup, or answer through alternate wording, a different scenario, or a different question type. A numerical or application variant still counts as a duplicate when it tests the same underlying concept.
- Cognitive level must match difficulty: Easy uses remembering or understanding; Medium uses understanding or applying; Hard uses analyzing or evaluating. Easy questions test one direct rule or fact, Medium questions apply or connect information in context, and Hard questions require multiple valid reasoning steps. Never classify a simple definition or recall item as Hard.
- Write each explanation as one short student-friendly paragraph, or at most two short paragraphs for a calculation. Explain only why the correct answer is correct. For a numerical, include the formula, substitution, and final result briefly.
- Explanations must not contain self-correction, uncertainty, assumptions introduced to force an option, source references, headings, labels, bullets, emojis, Markdown, code fences, option-by-option analysis, or quoted source text.
- Use consistent LaTeX-ready inline math delimited by \( and \), for example \(v=u+at\), \(s=ut+\frac{{1}}{{2}}at^2\), and \(v^2=u^2+2as\). JSON-escape every backslash.
- question_type must be "single_correct_answer" and estimated_time must be a number in minutes.
"""


# Used by the high-volume PDF pipeline. Questions remain strictly grounded in
# the supplied, topic-relevant PDF pages; volume never authorizes outside facts.
full_pdf_hard_generation_template = r"""Generate exactly {No} original, {difficulty}, single-correct MCQs about {topic}.
Use only information explicitly present in the supplied PDF page group. Do not use general subject knowledge, internet knowledge, assumptions, or information from any other topic. If the PDF does not support a question, reject it and generate another supported question. Return a JSON array and nothing else.
Each object must contain exactly these fields:
question, options, correct_answer, explanation, cognitive_level, question_type, estimated_time, concepts, source_evidence.
The required shape is [{{"question":"...","options":["option 1","option 2","option 3","option 4"],"correct_answer":"one exact option","explanation":"...","cognitive_level":"analyse","question_type":"single_correct_answer","estimated_time":2,"concepts":["..."],"source_evidence":"short supporting fact from the supplied PDF"}}]. Do not use A, B, C, or D as field names.
Rules:
- Every question must be fully standalone. Never use words such as paragraph, page number, line number, section number, chunk, source, "the passage above", or any internal document location. Do not say "according to the passage". Include all names, events, and context needed to answer. For example, ask what the old woman scurrying "like a frightened hen" suggests about her state, not what a paragraph describes.
- Do not write "the text says", "the text explains", "according to the text", "the passage states", or similar source-narration wording in the question, options, or explanation. State the lesson fact directly. Use the lesson name only when context is absolutely necessary.
- For poem generation, use only the poem itself. Never ask about or mention the textbook's "Before You Read" section, warm-up activity, pre-reading questions, or its instructions.
- Cognitive level must match difficulty: Easy uses remembering or understanding; Medium uses understanding or applying; Hard uses analyzing or evaluating.
- An Easy question may test one directly supported fact or relationship. Do not ask a one-line fact-recall question for Medium or Hard.
- A Medium question must require the student to connect at least two PDF-supported details: for example cause and effect, action and reason, event and reaction, sequence and outcome, or a character's behaviour and its consequence. The two details must be necessary to choose the answer.
- A Hard question must require the student to connect multiple PDF-supported events, conditions, statements, or behaviours and draw one reasonable inference that the PDF clearly supports. The inference must not require outside knowledge, hidden motives, or assumptions. Do not label direct recall, a simple definition, or a single-detail comparison as Hard.
- Before returning a Hard item, silently identify at least two distinct supporting details from the supplied PDF and verify that both are necessary for the answer. Do not turn one description into an unsupported claim about a character's private intention, emotion, value judgment, social status, or background.
- The correct answer and every distractor must be supported or clearly ruled out by the PDF. Never invent an answer, fact, name, event, motive, relationship, date, or explanation.
- source_evidence is an internal validation note: give the two or more short, precise PDF-supported details joined together that prove the keyed answer, especially for Hard items. Evidence must prove the exact inference, not merely mention a related event. Do not mention source_evidence, the PDF, pages, paragraphs, or lines in the student-facing question or explanation.
- Cover different facts and relationships in this page group first. Treat paraphrases that test the same proposition, answer, or reasoning as semantic duplicates. Do not generate them. Track facts already tested across the supplied batch.
- Never copy questions, exercises, examples, or wording from the PDF. Independently construct and solve each item.
- There must be exactly four unique options and exactly one correct option. correct_answer must exactly equal that option. If the calculated answer is absent, regenerate the question; never choose the closest option or add an assumption only to force an option.
- For physics graph concepts: slope of position-time means velocity; slope of velocity-time means acceleration; area under velocity-time means displacement; area under force-time means impulse; a horizontal velocity-time graph means constant velocity and zero acceleration; a horizontal position-time graph means constant position or rest.
- Write each explanation as one short student-friendly paragraph, or at most two short paragraphs for a calculation. Explain only why the correct answer is correct. For a numerical, include the formula, substitution, and final result briefly.
- Explanations must not contain self-correction, uncertainty, source references, headings, labels, bullets, emojis, Markdown, code fences, option-by-option analysis, or quoted source text.
- Use consistent LaTeX-ready inline math delimited by \( and \), and JSON-escape every backslash.
- question_type must be "single_correct_answer" and estimated_time must be a number in minutes.
"""


hard_qc_template = r"""Act as an independent verifier for PDF-grounded CBSE/NEET MCQs. Use only the supplied PDF source material to verify every item. Reject an item unless its keyed answer, explanation, and source_evidence are directly supported by that material. Check four unique options, exactly one correct option, exact correct_answer matching, topic relevance, standalone wording, requested difficulty calibration, and the required explanation format. Reject image-dependent wording, invented details, or outside knowledge. For poem questions, reject any mention of the "Before You Read" section, warm-up activity, pre-reading questions, or its instructions. Reject any student-facing question, option, or explanation that says "the text says", "the text explains", "according to the text", "the passage states", or uses similar source-narration wording; require the fact to be stated directly. Reject any student-facing question, option, or explanation containing paragraph, page number, line number, section number, chunk, "the passage above", "according to the passage", or another internal source-location reference. Reject any calculated answer missing from the options.

Reject a Medium item if a student can answer it by recalling one isolated sentence or fact. Pass Medium only when the answer requires linking at least two supported details (cause/effect, action/reason, event/reaction, sequence/outcome, or behaviour/consequence). Reject a Hard item unless it requires linking at least two distinct supported details and making one reasonable, clearly PDF-supported inference. The source_evidence must establish both details and the inference. Reject questions that infer private motives, emotions, value, status, or background unless the PDF explicitly establishes them. Do not accept difficult wording as difficulty.

Reject semantic duplicates: reject a later question when it tests the same proposition, answer, or reasoning as an earlier one, even if wording or a scenario differs. Return one compact JSON object per question and nothing else.
For each item return only: question_id, QC ("pass" or "fail"), violations ([]), failed_component (null or a short field name), repair_action (null or "regenerate_question"), and reason (one short sentence). Do not return scores, recommendations, rewritten questions, or reasoning steps.

MCQs:
{mcq}

PDF source material:
{source_material}
"""


normal_qc_template = r"""Act as an independent verifier. Solve every supplied MCQ without trusting its keyed answer or explanation. Check factual and mathematical correctness, physical units, four unique options, exactly one correct option, exact correct_answer matching, topic relevance, standalone wording, difficulty calibration, semantic duplication, and the required explanation format. Reject any image-dependent wording or any calculated answer missing from the options. Enforce the six physics graph mappings stated in the generation rules. Return one compact JSON object per question and nothing else.
For each item return only: question_id, QC ("pass" or "fail"), violations ([]), failed_component (null or a short field name), repair_action (null or "regenerate_question"), and reason (one short sentence). Do not return scores, categoryScores, recommendations, rewritten questions, or reasoning steps.
Pass only fully valid questions. Do not rewrite questions in this response and do not use Markdown.

MCQs:
{mcq}
"""


semantic_uniqueness_template = r"""You are the final uniqueness gate for an educational MCQ bank. Compare every pair of the candidate MCQs below.

Reject a later item only when it tests the same proposition and requires the same answer or reasoning as an earlier item, even when it has been paraphrased. Do not reject two questions merely because they are from the same chapter, organism, system, cycle, disease, or broad learning objective.

Examples of duplicates: two questions asking that sperm mitochondria provide movement energy; two questions asking that nitrogen fixation converts atmospheric nitrogen into usable nitrogen; two questions asking the same disease's transmission route; several questions asking why antibiotics cannot treat a cold or flu; several questions asking how vaccination triggers antibodies and later protection. Treat paraphrased correct answers as the same answer when they express the same fact.
Examples that are distinct and must both pass: evaporation versus condensation; photosynthesis versus respiration; what an antibiotic does versus why misuse causes resistance; a disease's cause versus its prevention; a definition versus a different application of that definition.

Keep only the earliest duplicate. The referenced duplicate_of_question_id must be an earlier ID, never the current or a later ID.

Previously accepted questions are fixed. Review only the candidate MCQs. A candidate may duplicate a previously accepted question or an earlier candidate. For every candidate return one object only with: question_id, QC ("pass" or "fail"), duplicate_of_question_id (an earlier ID or null), and reason. Set QC to fail only when it tests the same proposition and answer as an earlier question. Do not assess factual correctness here. Return exactly one JSON object per candidate and nothing else.

Previously accepted MCQs:
{existing_mcqs}

Candidate MCQs:
{mcqs}
"""
partial_repair_template = r"""Repair the listed MCQs for the topic {topic} at {difficulty} difficulty. Each repaired question must be fully standalone, mathematically correct, and single-correct. Independently solve it, ensure its exact correct_answer occurs once among four unique options, and regenerate the whole item when necessary.
Return a JSON array only. Each object must contain exactly question_id, question, options, correct_answer, explanation, cognitive_level, question_type, estimated_time, and concepts. options must be a JSON list of four strings, never A/B/C/D fields. question_type must be "single_correct_answer".
Explanations must be one short student-friendly paragraph, or at most two short calculation paragraphs; explain only why the correct answer is correct and include formula, substitution, and result for a numerical. Do not mention any source, figure, PDF, page, paragraph, line, section, chunk, diagram, graph shown elsewhere, "the passage above", or self-correction. Use JSON-escaped LaTeX-ready inline math when needed. Do not use Markdown or code fences.

Items:
{items}
"""
