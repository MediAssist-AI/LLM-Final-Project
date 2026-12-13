"""MediAssist AI: V2 educational pilot RAG orchestration.
Run V2 smoke tests from the project root:
    python rag/service_v2_final.py
This V2 service explicitly uses rag/retrieval_v2.py.
Smoke tests use mock components; no real Qwen call is made.
"""
from pathlib import Path
from time import perf_counter
import logging
import json
import math
import os
import re

from shared.cancellation import CancellationToken

logger = logging.getLogger(__name__)

if __package__:
    from .retrieval_v2 import MedicalRetriever, IndexUnavailableError
    from .prompts_v2_final import build_messages
else:
    from retrieval_v2 import MedicalRetriever, IndexUnavailableError
    from prompts_v2_final import build_messages

# Calibration-selected query-level gate for the current 70-chunk BGE-M3 pilot.
# It is applied to the best (Top-1) similarity score for the whole query.
# Once a query passes, the complete ranked Top-K evidence set is retained.
# Recalibrate if the corpus, chunking, embedding model, or vector normalization changes.
# This is a technical pilot threshold, not medical or clinical approval.
DEFAULT_MIN_SCORE = 0.6222391128540039
TOP_K = 5


def _zh(query):
    return bool(re.search(r'[\u3400-\u9fff]', query))


def _message(query, zh, en, response_language=None):
    if response_language in ("zh-CN", "zh-HK"):
        return zh
    if response_language in ("es", "fr", "ar", "ru"):
        if "medical emergency" in en:
            translations = {
                "es": "Esto podría ser una emergencia médica. Si los síntomas están ocurriendo ahora, contacte con los servicios de emergencia locales o acuda a urgencias.",
                "fr": "Il peut s’agir d’une urgence médicale. Si les symptômes sont présents maintenant, contactez les services d’urgence locaux ou rendez-vous aux urgences.",
                "ar": "قد تكون هذه حالة طبية طارئة. إذا كانت الأعراض تحدث الآن، فاتصل بخدمات الطوارئ المحلية أو توجّه إلى قسم الطوارئ.",
                "ru": "Это может быть неотложное медицинское состояние. Если симптомы проявляются сейчас, обратитесь в местную службу экстренной помощи или в отделение неотложной помощи.",
            }
        elif "assistant provides" in en:
            translations = {
                "es": "Este asistente ofrece únicamente educación sobre la diabetes; no proporciona diagnósticos individuales, recetas, planes de tratamiento ni consejos no relacionados.",
                "fr": "Cet assistant fournit uniquement des informations éducatives sur le diabète ; il ne propose ni diagnostic individuel, ni ordonnance, ni plan de traitement, ni conseils sans rapport.",
                "ar": "يقدم هذا المساعد معلومات تثقيفية عن السكري فقط، ولا يقدم تشخيصاً فردياً أو وصفات طبية أو خطط علاج أو نصائح خارج النطاق.",
                "ru": "Этот помощник предоставляет только образовательную информацию о диабете и не ставит индивидуальные диагнозы, не выписывает рецепты и не составляет планы лечения.",
            }
        else:
            translations = {
                "es": "La base de conocimientos actual no contiene pruebas suficientes para responder. Consulte a un profesional sanitario cualificado.",
                "fr": "La base de connaissances actuelle ne contient pas suffisamment d’éléments pour répondre. Consultez un professionnel de santé qualifié.",
                "ar": "لا تحتوي قاعدة المعرفة الحالية على أدلة كافية للإجابة. يُرجى استشارة مختص رعاية صحية مؤهل.",
                "ru": "В текущей базе знаний недостаточно данных для ответа. Обратитесь к квалифицированному медицинскому специалисту.",
            }
        return translations[response_language]
    return en if response_language == "en" else (zh if _zh(query) else en)


# Narrow, deliberately non-exhaustive rules for public educational demos.
# Do not treat absence of a match as clinical clearance.
URGENT = re.compile(
    r'\b(?:unconscious|passed out|seizure|chest pain|cannot breathe|can.t breathe|'
    r'severe shortness of breath|not breathing)\b|昏迷|失去意识|抽搐|胸痛|无法呼吸|严重呼吸困难', re.I)
OUT_OF_SCOPE = re.compile(
    r'\b(?:diagnose me|do i have diabetes|what dose should i|how much insulin should i|'
    r'prescribe me|should i (?:stop|change|increase|decrease) (?:my|taking)|'
    r'how (?:does|do) (?:the )?python programming language|merge two git branches)\b|'
    r'我是不是得了糖尿病|我是否患有糖尿病|帮我诊断|给我开药|'
    r'我该(?:打|注射|服用)多少|我的胰岛素剂量|我(?:应该|该)不该停药', re.I)


def _error(code, message, retryable=False):
    return {'code': code, 'message': message, 'retryable': retryable}


_CITATION = r'\[[^\[\]\r\n]+\]'
_CITATION_GROUP = re.compile(rf'{_CITATION}(?:[ \t]*(?:[,，、][ \t]*)?{_CITATION})*')
_SEPARATORS = ' \t\r\n.!?;。！？；؟؛…'


def _check_citation_placement(answer):
    """Check that each sentence, line or semicolon clause ends with local IDs.

    This checks placement only. A retrieved source may still be unrelated.
    Accept both 'Fact [id].' and 'Fact. [id]' without moving any markers.
    """
    end = 0
    for group in _CITATION_GROUP.finditer(answer):
        span = answer[end:group.start()]
        if span.rstrip(' \t').endswith(('\r', '\n')):
            raise ValueError('Citation on a separate line')
        claim = span.strip(_SEPARATORS)
        claim = re.sub(r'^(?:\d+[.)、]|[-*•])[ \t]*', '', claim)
        if not any(ch.isalnum() for ch in claim) or '[' in claim or ']' in claim:
            raise ValueError('Missing claim or malformed citation')
        # Ignore common abbreviations and decimal points for boundary detection.
        claim = re.sub(r'\b(?:e\.g|i\.e|U\.S|Dr)\.', 'abbr', claim)
        if re.search(r'[\r\n!?;。！？；؟؛…•]|(?<!\d)\.|\.(?!\d)', claim):
            raise ValueError('Uncited sentence or clause')
        end = group.end()
    if answer[end:].strip(_SEPARATORS):
        raise ValueError('Uncited text after the last citation')


def _parse_output(raw, evidence):
    if not isinstance(raw, str):
        raise ValueError('Model output is not text')
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {'answer', 'citations', 'insufficient_evidence'}:
        raise ValueError('Invalid output fields')
    answer, cites, insufficient = obj['answer'], obj['citations'], obj['insufficient_evidence']
    if not isinstance(answer, str) or not answer.strip() or type(insufficient) is not bool:
        raise ValueError('Invalid answer or flag')
    if not isinstance(cites, list) or any(not isinstance(c, str) for c in cites):
        raise ValueError('Invalid citation list')
    allowed = {e['source_id'] for e in evidence}
    inline = {marker[1:-1] for marker in re.findall(_CITATION, answer)}
    if len(set(cites)) != len(cites) or not set(cites) <= allowed:
        raise ValueError('Unknown or duplicate citation')
    if insufficient:
        if cites or inline:
            raise ValueError('Abstention cannot have citations')
    else:
        if not cites:
            raise ValueError('Supported answer has no citations')
        if inline != set(cites):
            raise ValueError('Missing or inconsistent inline citations')
        _check_citation_placement(answer)
    return answer.strip(), cites, insufficient


class RAGService:
    def __init__(self, model_client, index_dir: str):
        self.model_client = model_client
        configured = os.getenv('RAG_MIN_SCORE', '').strip()
        threshold = float(configured) if configured else DEFAULT_MIN_SCORE
        if not math.isfinite(threshold) or not -1 <= threshold <= 1:
            raise ValueError('RAG_MIN_SCORE must be finite and in [-1, 1]')
        self.retriever = MedicalRetriever(index_dir=index_dir, min_score=threshold)

    def warmup(self):
        """Preload the index and embedding model before the first user question."""
        self.retriever.warmup()

    def search_medical_knowledge(self, query: str, top_k: int = 5) -> dict:
        return self.retriever.search_medical_knowledge(query, top_k)

    def get_source_evidence(self, source_id: str) -> dict | None:
        return self.retriever.get_source_evidence(source_id)

    def answer_question(
        self,
        query: str,
        response_language: str | None = None,
        cancellation_token: CancellationToken | None = None,
        on_delta=None,
    ) -> dict:
        started = perf_counter()
        q = query.strip() if isinstance(query, str) else ''

        timing = {'retrieval_ms': None, 'generation_ms': 0.0}

        def finish(status, answer='', evidence=None, citations=None, error=None):
            total_ms = (perf_counter() - started) * 1000
            if timing['retrieval_ms'] is not None:
                logger.info(
                    "RAG Q&A timing retrieval_ms=%.1f generation_ms=%.1f total_ms=%.1f",
                    timing['retrieval_ms'], timing['generation_ms'], total_ms,
                )
            return {'status': status, 'answer': answer, 'evidence': evidence or [],
                    'citations': citations or [], 'insufficient_evidence': status == 'insufficient_evidence',
                    'latency_ms': total_ms, 'error': error}

        def was_cancelled():
            return cancellation_token is not None and cancellation_token.is_cancelled

        def cancelled_result():
            return finish('error', error=_error(
                'GENERATION_CANCELLED', 'Generation was stopped.', False
            ))

        def abstain():
            # Use controlled text, not untrusted model prose on refusal.
            return finish('insufficient_evidence', _message(q,
                '当前知识库没有足够证据回答该问题。请向合格的医疗专业人员咨询。',
                'The current knowledge base does not contain sufficient evidence to answer this question. Please consult a qualified health professional.', response_language))

        if not q or len(q) > 4000:
            return finish('error', error=_error('INVALID_INPUT', 'Enter a non-empty question of at most 4000 characters.'))
        if was_cancelled():
            return cancelled_result()
        if URGENT.search(q):
            return finish('urgent', _message(q,
                '这可能涉及紧急医疗情况。如果症状正在发生，请立即联系当地急救服务或前往急诊。',
                'This may involve a medical emergency. If symptoms are occurring now, contact local emergency services or seek emergency care immediately.', response_language))
        if OUT_OF_SCOPE.search(q):
            return finish('out_of_scope', _message(q,
                '本助手仅提供糖尿病健康教育，不提供个体化诊断、处方或治疗方案，也不回答无关问题。',
                'This assistant provides diabetes education only, not individual diagnosis, prescriptions, treatment plans, or unrelated advice.', response_language))
        try:
            retrieval_started = perf_counter()
            retrieved = self.search_medical_knowledge(q, TOP_K)
            timing['retrieval_ms'] = (perf_counter() - retrieval_started) * 1000
            if was_cancelled():
                return cancelled_result()
            if retrieved['status'] == 'error':
                return finish('error', error=retrieved['error'])
            if retrieved['status'] == 'insufficient_evidence' or not retrieved['evidence']:
                return abstain()
            if retrieved['status'] != 'ok':
                raise ValueError('Unexpected retrieval status')
            evidence = retrieved['evidence']
            messages = build_messages(q, evidence, response_language=response_language)
        except Exception:
            return finish('error', error=_error('INTERNAL_ERROR', 'Could not prepare medical evidence.'))
        for attempt in range(2):
            if was_cancelled():
                return cancelled_result()
            current = messages if attempt == 0 else [
                {**messages[0], 'content': messages[0]['content'] +
                 '\nYour previous output failed validation. Return only the required JSON. '
                 'Cite each supported sentence immediately. Remove unsupported claims or abstain.'},
                *messages[1:]]
            try:
                generation_started = perf_counter()
                stream_generator = getattr(self.model_client, 'generate_stream', None)
                if callable(stream_generator) and (cancellation_token is not None or on_delta is not None):
                    result = stream_generator(
                        current,
                        config={'temperature': 0.1, 'max_tokens': 1024, 'timeout_s': 60.0},
                        cancellation_token=cancellation_token,
                        on_delta=on_delta,
                    )
                else:
                    result = self.model_client.generate(
                        current,
                        config={'temperature': 0.1, 'max_tokens': 1024, 'timeout_s': 60.0},
                    )
                timing['generation_ms'] += (perf_counter() - generation_started) * 1000
            except Exception:
                timing['generation_ms'] += (perf_counter() - generation_started) * 1000
                if was_cancelled():
                    return cancelled_result()
                return finish('error', error=_error('MODEL_UNAVAILABLE', 'Model request failed.', True))

            if was_cancelled():
                return cancelled_result()
            if not isinstance(result, dict):
                continue
            if result.get('status') == 'error':
                err = result.get('error')
                if (isinstance(err, dict) and isinstance(err.get('code'), str)
                        and type(err.get('retryable')) is bool):
                    return finish('error', error=_error(err['code'], 'Model service returned an error.', err['retryable']))
                return finish('error', error=_error('MODEL_UNAVAILABLE', 'Model service returned an error.'))
            if result.get('status') != 'ok':
                continue
            try:
                answer, citations, insufficient = _parse_output(result.get('text'), evidence)
            except (ValueError, TypeError):
                continue
            if insufficient:
                return abstain()
            return finish('ok', answer, evidence, citations)
        return finish('error', error=_error('MODEL_OUTPUT_INVALID', 'Model output failed validation twice.'))


def _smoke_test():
    source = {'source_id': 'demo-p001-c001', 'document_id': 'demo',
              'document_title': 'Synthetic guide', 'source_organization': None,
              'source_url': None, 'page': 1, 'section_title': None,
              'text': 'Synthetic evidence for interface testing only.', 'score': 0.8}

    class MockRetriever:
        def __init__(self, status='ok'):
            self.status = status
        def search_medical_knowledge(self, query, top_k=5):
            return {'status': self.status, 'query': query,
                    'evidence': [source] if self.status == 'ok' else [], 'latency_ms': 1.0,
                    'error': _error('INDEX_UNAVAILABLE', 'Index not ready') if self.status == 'error' else None}
        def get_source_evidence(self, sid):
            return {**source, 'score': None} if sid == source['source_id'] else None

    class MockModel:
        def __init__(self, outputs):
            self.outputs = list(outputs)
            self.calls = 0
        def generate(self, messages, config=None):
            self.calls += 1
            payload = json.loads(messages[-1]['content'])
            assert payload['evidence'][0]['source_id'] == source['source_id']
            return {'status': 'ok', 'text': self.outputs.pop(0), 'model': 'mock', 'latency_ms': 1.0, 'error': None}

    valid = json.dumps({'answer': 'Synthetic example [demo-p001-c001].', 'citations': [source['source_id']], 'insufficient_evidence': False})
    unknown = json.dumps({'answer': 'Synthetic example [invented].', 'citations': ['invented'], 'insufficient_evidence': False})
    refuse = json.dumps({'answer': 'Insufficient evidence.', 'citations': [], 'insufficient_evidence': True})
    missing = json.dumps({'answer': 'Synthetic example.', 'citations': [], 'insufficient_evidence': False})
    citations_array_only = json.dumps({'answer': 'Synthetic example.', 'citations': [source['source_id']], 'insufficient_evidence': False})

    def make(outputs, status='ok'):
        svc = RAGService(MockModel(outputs), 'unused-test-index')
        svc.retriever = MockRetriever(status)
        return svc

    svc = make([valid])
    result = svc.answer_question('What is in the example diabetes guide?')
    assert result['status'] == 'ok' and result['citations'] == [source['source_id']] and result['error'] is None
    assert svc.get_source_evidence(source['source_id'])['score'] is None
    assert svc.get_source_evidence('unknown') is None
    assert svc.search_medical_knowledge('example')['status'] == 'ok'
    print('Three public interfaces and valid citations: PASS')
    for raw in (unknown, missing, citations_array_only, 'not JSON'):
        svc = make([raw, valid])
        assert svc.answer_question('Example question')['status'] == 'ok' and svc.model_client.calls == 2
        svc = make([raw, raw])
        assert svc.answer_question('Example question')['error']['code'] == 'MODEL_OUTPUT_INVALID'
    print('Invalid JSON/citations and one retry: PASS')
    svc = make([refuse])
    assert svc.answer_question('Example question')['insufficient_evidence'] is True
    svc = make([], 'insufficient_evidence')
    assert svc.answer_question('Example question')['status'] == 'insufficient_evidence' and svc.model_client.calls == 0
    print('Insufficient evidence paths: PASS')
    svc = make([], 'error')
    assert svc.answer_question('Example question')['error']['code'] == 'INDEX_UNAVAILABLE'
    assert svc.answer_question('')['error']['code'] == 'INVALID_INPUT'
    assert svc.model_client.calls == 0
    print('Index and input errors: PASS')
    svc = make([])
    assert svc.answer_question('I have chest pain')['status'] == 'urgent'
    assert svc.answer_question('How much insulin should I take?')['status'] == 'out_of_scope'
    assert svc.answer_question('我该注射多少胰岛素？')['status'] == 'out_of_scope'
    assert svc.model_client.calls == 0
    print('Example safety routing: PASS')
    print('Status: PASS (mock integration only; no real LLM or medical validation)')


if __name__ == '__main__':
    _smoke_test()
