const CACHE_NAME = 'sportdiary-v2';
const STATIC_ASSETS = [
    '/login',
    '/register',
    '/offline',
    '/static/style.css',
    '/static/manifest.json',
    '/static/icons/icon.png',
    'https://cdn.jsdelivr.net/npm/chart.js'
];

// Установка: кэшируем базовые страницы и стили
self.addEventListener('install', (event) => {
    event.waitUntil(
        caches.open(CACHE_NAME).then((cache) => {
            return cache.addAll(STATIC_ASSETS).catch(err => console.log('Cache addAll error:', err));
        })
    );
    self.skipWaiting();
});

// Активация: удаляем старые версии кэша
self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) =>
            Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
        )
    );
    self.clients.claim();
});

// Перехват запросов
self.addEventListener('fetch', (event) => {
    const req = event.request;

    // POST/PUT/DELETE не кэшируем (сохранение тренировок требует интернета)
    if (req.method !== 'GET') return;

    // Для переходов по страницам: сначала сеть, потом кэш, потом страница /offline
    if (req.mode === 'navigate') {
        event.respondWith(
            fetch(req)
                .then((res) => {
                    const copy = res.clone();
                    caches.open(CACHE_NAME).then(cache => cache.put(req, copy));
                    return res;
                })
                .catch(() =>
                    caches.match(req).then(cached => cached || caches.match('/offline'))
                )
        );
        return;
    }

    // Для стилей, картинок, скриптов: сначала кэш, потом сеть
    event.respondWith(
        caches.match(req).then((cached) => {
            if (cached) return cached;
            return fetch(req).then((res) => {
                if (res && res.status === 200) {
                    const copy = res.clone();
                    caches.open(CACHE_NAME).then(cache => cache.put(req, copy));
                }
                return res;
            }).catch(() => cached);
        })
    );
});