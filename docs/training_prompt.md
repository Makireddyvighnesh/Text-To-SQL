# RL training prompt (exactly what the policy sees)

- **Model / renderer:** Qwen/Qwen3-8B, `qwen3_disable_thinking` (the empty `<think></think>` turns thinking off)
- **System prompt:** `PROMPTS["cot"]` in `text2sql_env/prompts.py`
- **User message:** `user_prompt_md` with the **schema v2** (`list_v2`: quoted identifiers, composite keys, join paths, value profiling)
- **Built by:** `BirdSQLEnv` in `text2sql_env/rl_env.py`
- **Example:** train question 2345 (`superstore`), 4131 prompt tokens

The model then writes its 7-step reasoning and a final ```sql block, sampled at temperature 1.0 with max 2,048 tokens.

## Reward for the completion
- **+1** if the executed result matches the gold result (relaxed: column order, extra or missing columns accepted; strict BIRD EX is logged separately)
- **-0.1** if there is no ```sql block or the response didn't end cleanly
- **0 to -0.5** soft overlong penalty from 1,536 tokens up to the 2,048 cap

## Full rendered prompt

````text
<|im_start|>system
You are an expert SQLite engineer. Given a database schema, an optional hint (evidence) and a question, reason step by step in plain text before writing the query. Use exactly these sections:

1. Understanding: restate what the question asks in your own words.
2. Intent and expected output: what the user wants, and exactly which columns (and how many rows) the answer should return. Return only what is asked, no extra columns.
3. Relevant schema: the tables, columns, join keys and literal values needed. Use the evidence and the example values to match exact column names and value formats.
4. Plan: the steps of the query (filters, joins, grouping, ordering, limits, aggregations, type casts for division).
5. Draft SQL: a first version of the query.
6. Re-check: verify every table and column name exists in the schema, joins are correct, the evidence was applied, NULLs and ties are handled, and the output columns match step 2. Fix any problems.
7. Final SQL: the corrected query inside a single ```sql code block. This must be the last code block in your answer. Stop writing immediately after it: no further checks, notes or repeats.<|im_end|>
<|im_start|>user
## Database Schema

### Table Name: central_superstore
* `Row ID` (INTEGER, primary key): the unique id for rows; examples: 1, 2, 3; range 1 to 4646
* `Order ID` (TEXT): the unique identifier for the order; examples: 'CA-2011-103800', 'CA-2011-112326', 'CA-2011-105417'
* `Order Date` (DATE): the date of the order; values: yyyy-mm-dd; examples: '2013-01-03', '2013-01-04', '2013-01-07'; date format YYYY-MM-DD
* `Ship Date` (DATE): the date of the shipment; values: yyyy-mm-dd  'shipment time' refers to the time interval between order_date and ship_date.; examples: '2013-01-07', '2013-01-08', '2013-01-12'; date format YYYY-MM-DD
* `Ship Mode` (TEXT): the ship mode of the order; values: First Class / Second Class / Standard Class  Among three ship modes, First Class has the fastest delivery speed, followed by Second Class and the speed of the Standard Class is the slowest.; all values (exact case): 'First Class', 'Same Day', 'Second Class', 'Standard Class'
* `Customer ID` (TEXT, foreign key -> people.`Customer ID`): the id of the customer; examples: 'DP-13000', 'PO-19195', 'VS-21820'
* Region (TEXT, foreign key -> people.Region): region of the customer's address; all values (exact case): 'Central'
* `Product ID` (TEXT, foreign key -> product.`Product ID`): the id of the product; examples: 'OFF-PA-10000174', 'OFF-LA-10003223', 'OFF-ST-10002743'
* Sales (REAL): the sales of the product; examples: 16.448, 11.784, 272.736; range 0.444 to 17499.95
* Quantity (INTEGER): the quantity of the product; examples: 2, 3, 7; range 1 to 14
* Discount (REAL): the discount of the product; values: original price = sales / (1- discount); examples: 0.2, 0.8, 0.6; range 0.0 to 0.8
* Profit (REAL): the profit that the company got by selling the product; values: total cost of products = sales / (1- discount) * quantity - profit deficiency: if the value is negative; examples: 5.5512, 4.2717, -64.7748; range -3701.8928 to 8399.976
Join paths: central_superstore.`Product ID` = product.`Product ID`; central_superstore.Region = product.Region; central_superstore.`Customer ID` = people.`Customer ID`; central_superstore.Region = people.Region

### Table Name: east_superstore
* `Row ID` (INTEGER, primary key): the unique id for rows; examples: 4647, 4648, 4649; range 4647 to 10342
* `Order ID` (TEXT): the unique identifier for the order; examples: 'CA-2011-141817', 'CA-2011-130092', 'CA-2011-118192'
* `Order Date` (DATE): the date of the order; values: yyyy-mm-dd; examples: '2013-01-05', '2013-01-11', '2013-01-13'; date format YYYY-MM-DD
* `Ship Date` (DATE): the date of the shipment; values: yyyy-mm-dd  'shipment time' refers to the time interval between order_date and ship_date.; examples: '2013-01-12', '2013-01-14', '2013-01-18'; date format YYYY-MM-DD
* `Ship Mode` (TEXT): the ship mode of the order; values: First Class / Second Class / Standard Class  Among three ship modes, First Class has the fastest delivery speed, followed by Second Class and the speed of the Standard Class is the slowest.; all values (exact case): 'First Class', 'Same Day', 'Second Class', 'Standard Class'
* `Customer ID` (TEXT, foreign key -> people.`Customer ID`): the id of the customer; examples: 'MB-18085', 'SV-20365', 'MM-17920'
* Region (TEXT, foreign key -> people.Region): region of the customer's address; all values (exact case): 'East'
* `Product ID` (TEXT, foreign key -> product.`Product ID`): the id of the product; examples: 'OFF-AR-10003478', 'FUR-FU-10000010', 'OFF-PA-10002947'
* Sales (REAL): the sales of the product; examples: 19.536, 9.94, 37.408; range 0.852 to 11199.968
* Quantity (INTEGER): the quantity of the product; examples: 3, 2, 7; range 1 to 14
* Discount (REAL): the discount of the product; values: original price = sales / (1- discount); examples: 0.2, 0.0, 0.7; range 0.0 to 0.7
* Profit (REAL): the profit that the company got by selling the product; values: total cost of products = sales / (1- discount) * quantity - profit deficiency: if the value is negative; examples: 4.884, 3.0814, 13.0928; range -6599.978 to 5039.9856
Join paths: east_superstore.`Product ID` = product.`Product ID`; east_superstore.Region = product.Region; east_superstore.`Customer ID` = people.`Customer ID`; east_superstore.Region = people.Region

### Table Name: people
Composite primary key: (`Customer ID`, Region). Join on all of these columns together.
* `Customer ID` (TEXT): the id of the customers; examples: 'AA-10315', 'AA-10375', 'AA-10480'
* `Customer Name` (TEXT): the name of the customers; examples: 'Alex Avila', 'Allen Armold', 'Andrew Allen'
* Segment (TEXT): the segment that the customers belong to; values:  consumer  home office: synonym: headquarter.  corporate; all values (exact case): 'Consumer', 'Corporate', 'Home Office'
* Country (TEXT): the country of people; all values (exact case): 'United States'
* City (TEXT): the city of people; examples: 'Round Rock', 'Omaha', 'Springfield'
* State (TEXT): the state of people; values: please mention its full name in the question, by referring to https://www23.statcan.gc.ca/imdb/p3VD.pl?Function=getVD&TVD=53971 e.g., New York --> NY; examples: 'Texas', 'Nebraska', 'Missouri'
* `Postal Code` (INTEGER): the postal code; examples: 78664, 68104, 65807; range 1752 to 99301
* Region (TEXT): the region of people; values:  Central:  East:  West:  South:; all values (exact case): 'Central', 'East', 'South', 'West'

### Table Name: product
Composite primary key: (`Product ID`, Region). Join on all of these columns together.
* `Product ID` (TEXT): the id of products; examples: 'FUR-BO-10000112', 'FUR-BO-10000330', 'FUR-BO-10000362'
* `Product Name` (TEXT): the name of products; examples: 'Sauder Camden County Barrister Bookcase...', 'Sauder Inglewood Library Bookcases', "O'Sullivan 2-Shelf Heavy-Duty Bookcases...'
* Category (TEXT): the categories of products; values:  Furniture  Office Supplies  Technology; all values (exact case): 'Furniture', 'Office Supplies', 'Technology'
* `Sub-Category` (TEXT): the sub-categories of products; values:  Bookcases  Chairs  Furnishings  Tables  Appliances  Art  Binders  Envelopes  Fasteners  Labels  Paper  Storage  Supplies  Accessories  Copiers  Machines  Phones; all values (exact case): 'Accessories', 'Appliances', 'Art', 'Binders', 'Bookcases', 'Chairs', 'Copiers', 'Envelopes', 'Fasteners', 'Furnishings', 'Labels', 'Machines', 'Paper', 'Phones', 'Storage', 'Supplies', 'Tables'
* Region (TEXT): the region of products; values:  Central:  East:  West:  South:; all values (exact case): 'Central', 'East', 'South', 'West'

### Table Name: south_superstore
* `Row ID` (INTEGER, primary key): the unique id for rows; examples: 10343, 10344, 10345; range 10343 to 13582
* `Order ID` (TEXT): the unique identifier for the order; examples: 'CA-2011-106054', 'CA-2011-167199', 'CA-2011-149020'
* `Order Date` (DATE): the date of the order; values: yyyy-mm-dd; examples: '2013-01-06', '2013-01-10', '2013-01-13'; date format YYYY-MM-DD
* `Ship Date` (DATE): the date of the shipment; values: yyyy-mm-dd  'shipment time' refers to the time interval between order_date and ship_date.; examples: '2013-01-07', '2013-01-10', '2013-01-15'; date format YYYY-MM-DD
* `Ship Mode` (TEXT): the ship mode of the order; values: First Class / Second Class / Standard Class  Among three ship modes, First Class has the fastest delivery speed, followed by Second Class and the speed of the Standard Class is the slowest.; all values (exact case): 'First Class', 'Same Day', 'Second Class', 'Standard Class'
* `Customer ID` (TEXT, foreign key -> people.`Customer ID`): the id of the customer; examples: 'JO-15145', 'ME-17320', 'AJ-10780'
* Region (TEXT, foreign key -> people.Region): region of the customer's address; all values (exact case): 'South'
* `Product ID` (TEXT, foreign key -> product.`Product ID`): the id of the product; examples: 'OFF-AR-10002399', 'FUR-CH-10004063', 'OFF-BI-10004632'
* Sales (REAL): the sales of the product; examples: 12.78, 2573.82, 609.98; range 1.167 to 22638.48
* Quantity (INTEGER): the quantity of the product; examples: 3, 9, 2; range 1 to 14
* Discount (REAL): the discount of the product; values: original price = sales / (1- discount); examples: 0.0, 0.7, 0.2; range 0.0 to 0.7
* Profit (REAL): the profit that the company got by selling the product; values: total cost of products = sales / (1- discount) * quantity - profit deficiency: if the value is negative; examples: 5.2398, 746.4078, 274.491; range -3839.9904 to 3177.475
Join paths: south_superstore.`Product ID` = product.`Product ID`; south_superstore.Region = product.Region; south_superstore.`Customer ID` = people.`Customer ID`; south_superstore.Region = people.Region

### Table Name: west_superstore
* `Row ID` (INTEGER, primary key): the unique id for rows; examples: 13583, 13584, 13585; range 13583 to 19988
* `Order ID` (TEXT): the unique identifier for the order; examples: 'CA-2011-130813', 'CA-2011-157147', 'CA-2011-123477'
* `Order Date` (DATE): the date of the order; values: yyyy-mm-dd; examples: '2013-01-06', '2013-01-13', '2013-01-18'; date format YYYY-MM-DD
* `Ship Date` (DATE): the date of the shipment; values: yyyy-mm-dd  'shipment time' refers to the time interval between order_date and ship_date.; examples: '2013-01-08', '2013-01-18', '2013-01-21'; date format YYYY-MM-DD
* `Ship Mode` (TEXT): the ship mode of the order; values: First Class / Second Class / Standard Class  Among three ship modes, First Class has the fastest delivery speed, followed by Second Class and the speed of the Standard Class is the slowest.; all values (exact case): 'First Class', 'Same Day', 'Second Class', 'Standard Class'
* `Customer ID` (TEXT, foreign key -> people.`Customer ID`): the id of the customer; examples: 'LS-17230', 'BD-11605', 'DW-13195'
* Region (TEXT, foreign key -> people.Region): region of the customer's address; all values (exact case): 'West'
* `Product ID` (TEXT, foreign key -> product.`Product ID`): the id of the product; examples: 'OFF-PA-10002005', 'OFF-ST-10000078', 'FUR-BO-10003034'
* Sales (REAL): the sales of the product; examples: 19.44, 1325.85, 333.999; range 0.99 to 13999.96
* Quantity (INTEGER): the quantity of the product; examples: 3, 5, 4; range 1 to 14
* Discount (REAL): the discount of the product; values: original price = sales / (1- discount); examples: 0.0, 0.15, 0.2; range 0.0 to 0.7
* Profit (REAL): the profit that the company got by selling the product; values: total cost of products = sales / (1- discount) * quantity - profit deficiency: if the value is negative; examples: 9.3312, 238.653, 3.9294; range -3399.98 to 6719.9808
Join paths: west_superstore.`Product ID` = product.`Product ID`; west_superstore.Region = product.Region; west_superstore.`Customer ID` = people.`Customer ID`; west_superstore.Region = people.Region

## Evidence

names of all the products refers to "Product Name"; order CA-2011-112326 refers to "Order ID" = 'CA-2011-112326'; in the center refers to Region = 'Central';

## Question

Please list the names of all the products ordered in order CA-2011-112326 in superstores in the center.<|im_end|>
<|im_start|>assistant
<think>

</think>


````

## Gold SQL for this example

```sql
SELECT DISTINCT T2.`Product Name` FROM central_superstore AS T1 INNER JOIN product AS T2 ON T1.`Product ID` = T2.`Product ID` WHERE T1.`Order ID` = 'CA-2011-112326'
```
