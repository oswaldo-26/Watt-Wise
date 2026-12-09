# CS-03 implementation notes

## Calculation rules
1. Appliance monthly kWh = wattage × hours per day × quantity × 30 ÷ 1,000.
2. Meter interval kWh = later cumulative meter reading − earlier cumulative meter reading.
3. For a monthly estimate, the latest meter interval is normalized to 30 days: interval kWh × 30 ÷ interval days. If fewer than two readings exist, the appliance-based 30-day estimate is used.
4. Bill estimate = 30-day estimated kWh × electricity rate effective on today's date.
5. Electricity rates are effective-dated. The newest rate whose effective date is on or before the estimate date is selected.
6. Savings suggestions rank appliances by estimated daily kWh and show the estimated bill impact of reducing use by one hour per day.

## Validation and safeguards
- Appliance wattage must be greater than zero.
- Appliance daily use must be between 0 and 24 hours.
- Quantity must be a positive integer.
- Meter readings cannot be negative, duplicated by date, or out of chronological cumulative order.
- Electricity rates cannot be negative or duplicated by effective date.
- The application warns before deleting records.

## Scope and limitations
- One local household workspace; no authentication or multi-household tenancy is included because those are not listed as required CS-03 features.
- Meter readings are cumulative kWh values. Enter the total shown on the physical meter.
- The estimated bill is not an official utility bill and excludes taxes, fixed fees, adjustments and other provider-specific charges.
- The sample starting rate is ₱13.2655/kWh and must be changed to the actual rate on the household's bill.
