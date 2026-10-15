/**
 * 입력이 멈춘 뒤 한 번만 실행하는 지연 호출.
 * @template {unknown[]} A
 * @param {(...args: A) => void} fn
 * @param {number} delayMs
 */
export function debounce(fn, delayMs) {
  let timer = null;
  const debounced = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delayMs);
  };
  debounced.cancel = () => clearTimeout(timer);
  return debounced;
}
