import logging
from typing import List, Dict, Optional
from .metrics import get_all_domain_stats
from .balancer import balancer

log = logging.getLogger(__name__)

# Веса для формулы ранжирования
WEIGHT_THROUGHPUT = 0.6  # Пропускная способность (самое важное для видео)
WEIGHT_SUCCESS_RATE = 0.3  # Стабильность подключения
WEIGHT_LATENCY = 0.1  # Время отклика (менее критично для видео)

# Минимальное количество измерений для доверия статистике
MIN_SAMPLES_FOR_TRUST = 5


def _normalize(values: List[float]) -> List[float]:
    """
    Нормализует список значений в диапазон [0, 1].
    Если все значения одинаковые, возвращает список единиц.
    """
    if not values:
        return []
    
    min_val = min(values)
    max_val = max(values)
    
    if max_val == min_val:
        return [1.0] * len(values)
    
    return [(v - min_val) / (max_val - min_val) for v in values]


def rank_domains(dc: int, is_media: bool, domains: List[str], 
                 healthcheck_latencies: Optional[Dict[str, float]] = None) -> List[str]:
    """
    Ранжирует домены по их производительности.
    
    Args:
        dc: Номер DC (2, 4, 203 и т.д.)
        is_media: True если это медиа-трафик
        domains: Список доменов для ранжирования
        healthcheck_latencies: Dict[domain, latency_ms] из Health-Check (для холодного старта)
    
    Returns:
        Отсортированный список доменов (лучшие первыми)
    """
    if not domains:
        return []
    
    # Получаем статистику по всем доменам для этого DC
    stats = get_all_domain_stats(dc, is_media)
    
    # Если статистики нет или её мало — используем Health-Check latency
    domains_with_data = [d for d in domains if d in stats and stats[d]['total_connections'] >= MIN_SAMPLES_FOR_TRUST]
    
    if not domains_with_data:
        # Холодный старт: используем latency из Health-Check
        log.debug("No historical data for DC%d%s, using Health-Check latency for ranking", 
                  dc, 'm' if is_media else '')
        
        if healthcheck_latencies:
            # Сортируем по latency (меньше = лучше)
            return sorted(domains, key=lambda d: healthcheck_latencies.get(d, float('inf')))
        else:
            # Нет даже Health-Check данных — возвращаем как есть
            return domains
    
    # У нас есть достаточно данных для ранжирования
    log.debug("Ranking %d domains for DC%d%s based on historical metrics", 
              len(domains_with_data), dc, 'm' if is_media else '')
    
    # Извлекаем метрики для доменов с данными
    throughputs = [stats[d]['avg_throughput_bps'] for d in domains_with_data]
    success_rates = [stats[d]['success_rate'] for d in domains_with_data]
    latencies = [stats[d]['avg_latency_ms'] for d in domains_with_data]
    
    # Нормализуем метрики
    norm_throughputs = _normalize(throughputs)
    norm_success = _normalize(success_rates)
    # Для latency инвертируем: меньше latency = больше score
    norm_latency_inv = [1.0 - v for v in _normalize(latencies)]
    
    # Вычисляем score для каждого домена
    scores = []
    for i, domain in enumerate(domains_with_data):
        score = (
            norm_throughputs[i] * WEIGHT_THROUGHPUT +
            norm_success[i] * WEIGHT_SUCCESS_RATE +
            norm_latency_inv[i] * WEIGHT_LATENCY
        )
        scores.append((domain, score, stats[domain]))
    
    # Сортируем по score (больше = лучше)
    scores.sort(key=lambda x: x[1], reverse=True)
    
    # Логируем топ-3 домена
    if scores:
        top3 = scores[:3]
        log.debug("Top 3 domains for DC%d%s: %s", 
                  dc, 'm' if is_media else '',
                  ', '.join([f"{d}({s:.2f})" for d, s, _ in top3]))
    
    # Формируем итоговый список: сначала ранжированные, потом остальные (без данных)
    ranked_domains = [d for d, _, _ in scores]
    unraked_domains = [d for d in domains if d not in ranked_domains]
    
    return ranked_domains + unraked_domains


def get_domain_score(domain: str, dc: int, is_media: bool) -> Optional[float]:
    """
    Возвращает score конкретного домена (для отладки/логирования).
    
    Returns:
        Score в диапазоне [0, 1] или None если данных нет.
    """
    stats = get_all_domain_stats(dc, is_media)
    
    if domain not in stats or stats[domain]['total_connections'] < MIN_SAMPLES_FOR_TRUST:
        return None
    
    # Для одного домена нормализация не имеет смысла, возвращаем "сырой" score
    s = stats[domain]
    # Упрощённая формула без нормализации (для сравнения в логах)
    raw_score = (
        (s['avg_throughput_bps'] / 1_000_000) * WEIGHT_THROUGHPUT +  # MB/s
        s['success_rate'] * WEIGHT_SUCCESS_RATE +
        (1.0 / (s['avg_latency_ms'] + 1)) * WEIGHT_LATENCY * 1000  # Инвертированная latency
    )
    return raw_score
