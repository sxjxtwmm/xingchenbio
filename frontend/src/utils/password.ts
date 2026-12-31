export const PASSWORD_CHARSETS = {
  upper: "ABCDEFGHJKLMNPQRSTUVWXYZ",
  lower: "abcdefghijkmnpqrstuvwxyz",
  digits: "23456789",
  symbols: "@#%&*+-=?",
} as const;

const PASSWORD_POOLS = [
  PASSWORD_CHARSETS.upper,
  PASSWORD_CHARSETS.lower,
  PASSWORD_CHARSETS.digits,
  PASSWORD_CHARSETS.symbols,
] as const;

const PASSWORD_ALPHABET = PASSWORD_POOLS.join("");
const MIN_PASSWORD_LENGTH = 8;
const MAX_PASSWORD_LENGTH = 128;
const UINT32_RANGE = 0x1_0000_0000;

export function isStrongPassword(value: string): boolean {
  return value.length >= MIN_PASSWORD_LENGTH && /[A-Za-z]/.test(value) && /\d/.test(value);
}

function randomIndex(max: number): number {
  if (!Number.isInteger(max) || max < 1 || max > UINT32_RANGE) {
    throw new RangeError(`max must be an integer between 1 and ${UINT32_RANGE}`);
  }
  if (max === 1) return 0;

  const cryptoObj = globalThis.crypto;
  if (!cryptoObj || typeof cryptoObj.getRandomValues !== "function") {
    throw new Error("Web Crypto API (crypto.getRandomValues) is unavailable");
  }

  const limit = UINT32_RANGE - (UINT32_RANGE % max);
  const buf = new Uint32Array(1);
  let value = 0;
  do {
    cryptoObj.getRandomValues(buf);
    value = buf[0];
  } while (value >= limit);

  return value % max;
}

export function generateRandomPassword(length = 16): string {
  if (!Number.isInteger(length) || length < MIN_PASSWORD_LENGTH || length > MAX_PASSWORD_LENGTH) {
    throw new RangeError(
      `Password length must be an integer between ${MIN_PASSWORD_LENGTH} and ${MAX_PASSWORD_LENGTH}`,
    );
  }

  const chars: string[] = PASSWORD_POOLS.map((pool) => pool.charAt(randomIndex(pool.length)));

  while (chars.length < length) {
    chars.push(PASSWORD_ALPHABET.charAt(randomIndex(PASSWORD_ALPHABET.length)));
  }

  for (let i = chars.length - 1; i > 0; i -= 1) {
    const j = randomIndex(i + 1);
    const tmp = chars[i];
    chars[i] = chars[j];
    chars[j] = tmp;
  }

  return chars.join("");
}
