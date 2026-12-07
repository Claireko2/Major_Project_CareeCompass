"""One registration per algorithm; page and evaluator remain unchanged."""
from .adapters.exact import ExactCanonicalAdapter
from .adapters.n3_v2 import N3V2Adapter

REGISTRY = {
    'Exact canonical baseline': ExactCanonicalAdapter,
    'N3 V2 (current application pipeline)': N3V2Adapter,
}
