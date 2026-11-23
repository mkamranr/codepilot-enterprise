from fastapi import APIRouter

from billing.discounts import apply_discount

router = APIRouter()


@router.post("/invoices/{invoice_id}/discount")
def discount_invoice(invoice_id: int, percent: float, total: float):
    return {"invoice_id": invoice_id, "total": apply_discount(total, percent)}
