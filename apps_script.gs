// Google Apps Script: appends each extracted invoice as a row in the active sheet.
// Deploy > New deployment > Web app > Execute as: Me, Who has access: Anyone.
function doPost(e) {
  var d = JSON.parse(e.postData.contents);
  var sheet = SpreadsheetApp.getActiveSheet();
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(["Received", "File", "Vendor", "Invoice No", "Date", "Currency", "Subtotal", "Tax", "Total", "Items"]);
  }
  sheet.appendRow([new Date(), d.filename, d.vendor_name, d.invoice_number, d.date,
                   d.currency, d.subtotal, d.tax, d.total, (d.items || []).length]);
  return ContentService.createTextOutput("ok");
}
