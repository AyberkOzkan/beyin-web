export function receiptText(receipt, translate) {
  return receipt.withheld_private > 0 ? translate("receipt.withheld", { count: receipt.withheld_private }) : receipt.summary;
}
