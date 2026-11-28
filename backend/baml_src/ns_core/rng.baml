// Deterministic SHA-256 counter RNG (pure, zero wall-clock or OS entropy).

const SEAT_FIRST_NAMES: string[] = [
    "Arthur",
    "Beatrice",
    "Caleb",
    "Diana",
    "Edmund",
    "Florence",
    "Gideon",
    "Helena",
    "Isaac",
    "Josephine",
    "Kenneth",
    "Lydia",
    "Marcus",
    "Nadia",
    "Oscar",
    "Penelope",
    "Quentin",
    "Rosalind",
    "Sebastian",
    "Tabitha",
    "Ulysses",
    "Vivian",
    "Walter",
    "Xenia",
    "Yusuf",
    "Zara",
    "Alastair",
    "Clara",
    "Desmond",
    "Evelyn",
];

class SeededRng {
    seed: string,
    counter: int,

    function new(seed: string) -> Self throws never {
        SeededRng {
            seed: seed,
            counter: 0,
        }
    }

    function next_digest(self) -> uint8array throws never {
        let h = baml.crypto.Sha256.new();
        h.update(`${self.seed}:${self.counter}`.to_utf8());
        self.counter += 1;
        h.finish()
    }

    // Returns a deterministic non-negative 48-bit integer from the SHA-256 stream.
    function next_u48(self) -> int throws never {
        let digest = self.next_digest();
        let b0 = digest.at(0) ?? 0;
        let b1 = digest.at(1) ?? 0;
        let b2 = digest.at(2) ?? 0;
        let b3 = digest.at(3) ?? 0;
        let b4 = digest.at(4) ?? 0;
        let b5 = digest.at(5) ?? 0;
        b0 * 1099511627776 + b1 * 4294967296 + b2 * 16777216 + b3 * 65536 + b4 * 256 + b5
    }

    // Uniform integer in [0, bound). Throws if bound <= 0.
    function next_int(self, bound: int) -> int throws baml.errors.InvalidArgument {
        if (bound <= 0) {
            throw baml.errors.InvalidArgument {
                message: `bound must be positive, got ${bound}`,
            };
        }
        self.next_u48() % bound
    }

    // Uniform float in [0.0, 1.0).
    function next_float(self) -> float throws never {
        self.next_u48() * 1.0 / 281474976710656.0
    }

    // Fisher-Yates shuffle returning a new array (does not mutate input).
    function shuffle<T>(self, items: T[]) -> T[] throws baml.errors.InvalidArgument {
        let copy = items.map((x) -> { x });
        let n = copy.length();
        let i = n - 1;
        while (i > 0) {
            let j = self.next_int(i + 1);
            let a = copy.at(i);
            let b = copy.at(j);
            if (a != null && b != null) {
                copy[i] = b;
                copy[j] = a;
            }
            i -= 1;
        }
        copy
    }
}

function deterministic_seat_names(seed: string, count: int) -> string[]
    throws baml.errors.InvalidArgument
{
    let rng = SeededRng.new(`${seed}:seat_names`);
    let shuffled = rng.shuffle(SEAT_FIRST_NAMES);
    shuffled.slice(0, count)
}
