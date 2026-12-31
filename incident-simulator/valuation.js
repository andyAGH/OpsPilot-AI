import http from 'k6/http';
import { check, sleep } from 'k6';

export const options = {
  vus: 5,
  duration: '30s',
  thresholds: {
    http_req_duration: ['p(95)<300'],
    http_req_failed: ['rate==0'],
    checks: ['rate==1'],
  },
};

export default function () {
  // Cycle through 100 seeded portfolios, starting each user at a different ID.
  const index = (__VU - 1 + __ITER) % 100;
  const id = 'PF-' + (10001 + index);
  const response = http.get('http://api:18080/api/v1/portfolios/' + id + '/valuation', {
    timeout: '10s',
    redirects: 0,
    tags: { name: 'GET portfolio valuation' },
  });

  let body;
  try {
    body = response.json();
  } catch {
    body = null; // A non-JSON error should fail the checks without stopping the test.
  }
  check(response, {
    'HTTP 200': r => r.status === 200,
    'correct portfolio': () => body?.portfolioId === id && body.holdingsCount === 2,
    'correct SGD value': () => body?.currency === 'SGD' &&
      body.totalMarketValue === (100 + index) * 12.50 + 20 * 31.75,
  });
  sleep(0.5);
}
