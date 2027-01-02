/** AI News Daily: latest-request-only archive browsing and category filters. */
let requestVersion = 0;
let latestDate = '';
let selectedCategory = 'all';

document.addEventListener('DOMContentLoaded', () => {
    initCategoryFilter();
    initDateSelector();
});

function initCategoryFilter() {
    const buttons = document.querySelectorAll('.filter-btn');
    buttons.forEach(btn => btn.addEventListener('click', () => {
        setCategory(btn.dataset.category);
        applyCategoryFilter();
    }));
}

function setCategory(category) {
    selectedCategory = category;
    document.querySelectorAll('.filter-btn').forEach(btn => {
        btn.classList.toggle('active', btn.dataset.category === category);
    });
}

function applyCategoryFilter() {
    let visibleCount = 0;
    document.querySelectorAll('.news-card').forEach(card => {
        const visible = selectedCategory === 'all' || card.dataset.category === selectedCategory;
        card.classList.toggle('hidden', !visible);
        if (visible) {
            card.style.animationDelay = `${visibleCount * 0.05}s`;
            visibleCount++;
        }
    });
    if (!document.querySelector('#news-grid .loading')) updateArticleCount(visibleCount);
}

function initDateSelector() {
    const select = document.getElementById('date-select');
    if (!select || !select.options.length) return;
    latestDate = select.options[0].value;
    function dateFromUrl() {
        const date = new URL(window.location.href).searchParams.get('date');
        return Array.from(select.options).some(option => option.value === date) ? date : latestDate;
    }
    select.addEventListener('change', () => {
        const url = new URL(window.location.href);
        if (select.value === latestDate) url.searchParams.delete('date');
        else url.searchParams.set('date', select.value);
        if (url.href !== window.location.href) history.pushState(null, '', url);
        loadNewsData(select.value);
    });
    window.addEventListener('popstate', () => {
        select.value = dateFromUrl();
        loadNewsData(select.value);
    });
    const requestedDate = dateFromUrl();
    if (requestedDate !== select.value) {
        select.value = requestedDate;
        loadNewsData(requestedDate);
    }
}

async function loadNewsData(dateStr) {
    const grid = document.getElementById('news-grid');
    if (!grid) return;
    const version = ++requestVersion;
    setCategory('all');
    grid.innerHTML = '<div class="loading active"><div class="loading-spinner"></div><p style="color: var(--text-secondary);">ニュースを読み込み中...</p></div>';
    updateArticleCount(0);
    updateTimestamp('');

    try {
        const response = await fetch(`data/news_${encodeURIComponent(dateStr)}.json`);
        if (!response.ok) throw new Error('data unavailable');
        const data = await response.json();
        if (version !== requestVersion) return;
        if (data.date !== dateStr || !Array.isArray(data.articles)) throw new Error('invalid data');
        renderNewsCards(data.articles);
        updateTimestamp(data.generated_at);
    } catch (error) {
        if (version !== requestVersion) return;
        grid.innerHTML = `<div class="empty-state"><div class="empty-icon">📭</div><h2>データが見つかりません</h2><p>${escapeHtml(dateStr)}のニュースデータを読み込めませんでした。</p></div>`;
        updateArticleCount(0);
        updateTimestamp('');
    }
}

function dateMs(value) {
    if (typeof value !== 'string' || !value) return -Infinity;
    const normalized = /T/.test(value) && !/(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value + 'Z' : value;
    const timestamp = Date.parse(normalized);
    return Number.isFinite(timestamp) ? timestamp : -Infinity;
}

function jstDate(value, includeTime = false) {
    if (!Number.isFinite(dateMs(value))) return '';
    const options = {timeZone: 'Asia/Tokyo', year: 'numeric', month: '2-digit', day: '2-digit'};
    if (includeTime) Object.assign(options, {hour: '2-digit', minute: '2-digit', hourCycle: 'h23'});
    const parts = Object.fromEntries(new Intl.DateTimeFormat('ja-JP', options)
        .formatToParts(new Date(dateMs(value))).map(part => [part.type, part.value]));
    return `${parts.year}-${parts.month}-${parts.day}${includeTime ? ' ' + parts.hour + ':' + parts.minute : ''}`;
}

function safeUrl(value) {
    if (typeof value !== 'string') return '';
    try {
        const url = new URL(value);
        return (url.protocol === 'https:' || url.protocol === 'http:') ? url.href : '';
    } catch { return ''; }
}

function renderNewsCards(articles) {
    const grid = document.getElementById('news-grid');
    if (!grid) return;
    if (!articles.length) {
        grid.innerHTML = '<div class="empty-state"><div class="empty-icon">📭</div><h2>ニュースがありません</h2><p>この日のニュースデータは空です。</p></div>';
        updateArticleCount(0);
        return;
    }
    const colors = Array.from(document.querySelectorAll('.filter-btn'))
        .map(button => button.dataset.category).filter(category => category !== 'all');
    const sorted = [...articles].sort((a, b) => dateMs(b.published) - dateMs(a.published));
    grid.innerHTML = sorted.map((article, idx) => {
        const colorIndex = colors.indexOf(article.category);
        const catColor = (colorIndex < 0 ? colors.length : colorIndex) % 7;
        const thumbnail = safeUrl(article.thumbnail);
        const url = safeUrl(article.url);
        const thumbnailHtml = thumbnail
            ? `<div class="card-thumbnail"><img src="${escapeHtml(thumbnail)}" alt="" loading="lazy" onerror="this.parentElement.classList.add('no-image'); this.remove();"></div>`
            : '<div class="card-thumbnail no-image"></div>';
        const titleHtml = url ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(article.title)}</a>` : escapeHtml(article.title);
        const linkHtml = url ? `<a href="${escapeHtml(url)}" target="_blank" rel="noopener noreferrer" class="card-link">記事を読む →</a>` : '';
        const warning = article.summary_status === 'fallback' ? '<p class="summary-warning">⚠ 日本語要約未取得（原文）</p>' : '';
        return `
            <article class="news-card" data-category="${escapeHtml(article.category)}" id="card-${escapeHtml(article.id)}" style="animation-delay: ${idx * 0.05}s">
                ${thumbnailHtml}
                <div class="card-body">
                    <div class="card-header">
                        <span class="card-category cat-${catColor}">${escapeHtml(article.category)}</span>
                        <span class="card-source">${escapeHtml(article.source)}</span>
                    </div>
                    <h2 class="card-title">${titleHtml}</h2>
                    ${warning}
                    <p class="card-summary">${escapeHtml(article.summary)}</p>
                    <div class="card-footer">
                        <time class="card-date" datetime="${escapeHtml(article.published)}">${jstDate(article.published)}</time>
                        ${linkHtml}
                    </div>
                </div>
            </article>`;
    }).join('');
    applyCategoryFilter();
}

function updateArticleCount(count) {
    const badge = document.getElementById('article-count');
    if (badge) badge.textContent = `📰 ${count}件の記事`;
}

function updateTimestamp(value) {
    const badge = document.getElementById('updated-at');
    if (badge) badge.textContent = `🕐 更新: ${jstDate(value, true) || '不明'}`;
}

function escapeHtml(value) {
    return String(value ?? '').replace(/[&<>"']/g, char =>
        ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'})[char]);
}
