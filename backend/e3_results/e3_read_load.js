import http from 'k6/http';
import { Rate } from 'k6/metrics';
import exec from 'k6/execution';

const ids = JSON.parse(open('./certificate_ids.json'));
const BASE = 'http://127.0.0.1:8000';
const VUS = Number(__ENV.E3_VUS || 1);

const errors = new Rate('e3_errors');
const retrievalErrors = new Rate('retrieval_errors');
const verificationErrors = new Rate('verification_errors');

export const options = {
    scenarios: {
        read_load: {
            executor: 'constant-vus',
            vus: VUS,
            duration: '3m',
            gracefulStop: '35s',
        },
    },
    summaryTrendStats: [
        'avg', 'min', 'med', 'max', 'p(95)', 'p(99)'
    ],
    thresholds: {
        'http_req_duration{operation:retrieval}': ['p(95)>=0'],
        'http_req_duration{operation:verification}': ['p(95)>=0'],
        'http_reqs{operation:retrieval}': ['count>=0'],
        'http_reqs{operation:verification}': ['count>=0'],
    },
};

export default function () {
    const iteration = exec.scenario.iterationInTest;
    const id = ids[Math.floor(iteration / 2) % ids.length];

    const retrieve = iteration % 2 === 0;
    const operation = retrieve ? 'retrieval' : 'verification';

    const url = retrieve
        ? `${BASE}/get_certificate_pretty/?certificateId=${encodeURIComponent(id)}`
        : `${BASE}/verify/${encodeURIComponent(id)}`;

    const response = http.get(url, {
        tags: { operation: operation, name: operation },
        timeout: '30s',
    });

    let ok = false;

    if (response.status === 200) {
        try {
            const body = response.json();

            ok = body.success === true && (
                retrieve
                    ? body.certificate.statusText === 'REVOKED'
                    : body.valid === false
            );
        } catch (_) {
            ok = false;
        }
    }

    errors.add(!ok, { operation: operation });

    if (retrieve) {
        retrievalErrors.add(!ok);
    } else {
        verificationErrors.add(!ok);
    }
}

export function handleSummary(data) {
    return {
        [`e3_results/read_${VUS}vu_summary.json`]:
            JSON.stringify(data, null, 2),
    };
}
