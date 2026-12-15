const BARE_NUMBER = /^[-+]?(\d+\.?\d*|\.\d+)([eE][-+]?\d+)?$/;

export function isBareNumber(text: string): boolean {
  return BARE_NUMBER.test(text);
}

/** A bare number is in the unit the field shows; anything else (a quantity, an expression) carries its own. */
export function quantityOf(text: string, unit: string): string {
  const value = text.trim();
  return isBareNumber(value) && unit ? `${value} [${unit}]` : value;
}
