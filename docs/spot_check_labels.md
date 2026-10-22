# Label-cleaning spot check (random samples)

For each example: is the **final** label right? Note `ok` / `wrong` / `ambiguous` per number.


## Relabeled with DeepSeek's majority SQL


### 1. q2713 `regional_sales`
**Question:** Please indicate total order quantity of product Candles and calculate the percentage of such product among all the orders.

**Evidence:** total order quantity refers to Sum (Order Quantity); 'Candles' is the Products Name; percentage = Divide (Sum(Order Quantity where Product Name = 'Candles'), Sum(Order Quantity)) * 100

**Gold (old):**
```sql
SELECT SUM(CASE WHEN T1.`Product Name` = 'Candles' THEN T2.`Order Quantity` ELSE 0 END), CAST(SUM(CASE WHEN T1.`Product Name` = 'Candles' THEN T2.`Order Quantity` ELSE 0 END) AS REAL) * 100 / SUM(T2.`Order Quantity`) FROM Products AS T1 INNER JOIN `Sales Orders` AS T2 ON T2._ProductID = T1.ProductID INNER JOIN `Store Locations` AS T3 ON T3.StoreID = T2._StoreID
```
**New label:**
```sql
SELECT
    SUM(CASE WHEN p."Product Name" = 'Candles' THEN so."Order Quantity" ELSE 0 END) AS total_order_quantity_candles,
    ROUND(
        SUM(CASE WHEN p."Product Name" = 'Candles' THEN so."Order Quantity" ELSE 0 END) * 100.0
        / NULLIF(SUM(so."Order Quantity"), 0),
        2
    ) AS percentage_of_all_orders
FROM "Sales Orders" so
JOIN Products p
    ON so._ProductID = p.ProductID
```

**Judge:** candidate_correct (high): Query 2 uses all Sales Orders for the denominator, while Query 1's extra Store Locations join filters the denominator and yields a different percentage.


### 2. q7582 `image_and_language`
**Question:** How many images have "vegetable" and "fruits" as their object classes?

**Evidence:** images refer to IMG_ID; "vegetables" and "fruits" as object classes refer to OBJ_CLASS = 'vegetables' and OBJ_CLASS = 'fruits';

**Gold (old):**
```sql
SELECT COUNT(T1.IMG_ID) FROM IMG_OBJ AS T1 INNER JOIN OBJ_CLASSES AS T2 ON T1.OBJ_CLASS_ID = T2.OBJ_CLASS_ID WHERE T2.OBJ_CLASS = 'vegetables' OR T2.OBJ_CLASS = 'fruits'
```
**New label:**
```sql
SELECT COUNT(*)
FROM (
    SELECT io.IMG_ID
    FROM IMG_OBJ io
    JOIN OBJ_CLASSES oc
      ON io.OBJ_CLASS_ID = oc.OBJ_CLASS_ID
    WHERE oc.OBJ_CLASS IN ('vegetables', 'fruits')
    GROUP BY io.IMG_ID
    HAVING COUNT(DISTINCT oc.OBJ_CLASS) = 2
)
```

**Judge:** candidate_correct (high): Query 2 counts distinct IMG_IDs having both 'vegetables' and 'fruits' object classes, while Query 1 counts object rows with either class.


### 3. q5114 `address`
**Question:** For the county represented by Thompson Bennie G, how many bad aliases does it have?

**Evidence:** 

**Gold (old):**
```sql
SELECT COUNT(DISTINCT T2.bad_alias) FROM zip_congress AS T1 INNER JOIN avoid AS T2 ON T1.zip_code = T2.zip_code INNER JOIN congress AS T3 ON T1.district = T3.cognress_rep_id WHERE T3.first_name = 'Thompson' AND T3.last_name = 'Bennie G'
```
**New label:**
```sql
SELECT COUNT(*)
FROM avoid a
WHERE EXISTS (
    SELECT 1
    FROM country co
    JOIN country rep_co
      ON co.county = rep_co.county
     AND co.state = rep_co.state
    JOIN zip_congress zc
      ON rep_co.zip_code = zc.zip_code
    JOIN congress cg
      ON zc.district = cg.cognress_rep_id
    WHERE co.zip_code = a.zip_code
      AND (
          (cg.first_name = 'Thompson' AND cg.last_name LIKE 'Bennie G%')
          OR (cg.first_name LIKE 'Bennie G%' AND cg.last_name = 'Thompson')
      )
)
```

**Judge:** candidate_correct (high): Query2 correctly uses the country table to count bad aliases in the county represented by the congressperson, while Query1 ignores county and counts only district zip codes.


### 4. q3211 `donor`
**Question:** Is teacher "42d43fa6f37314365d08692e08680973" a New York teacher?

**Evidence:** teacher "42d43fa6f37314365d08692e08680973"refers to teacher_acctid = '42d43fa6f37314365d08692e08680973';

**Gold (old):**
```sql
SELECT teacher_ny_teaching_fellow end FROM projects WHERE teacher_acctid = '42d43fa6f37314365d08692e08680973'
```
**New label:**
```sql
SELECT CASE 
         WHEN EXISTS (
           SELECT 1
           FROM projects
           WHERE teacher_acctid = '42d43fa6f37314365d08692e08680973'
             AND teacher_ny_teaching_fellow = 't'
         ) THEN 'Yes'
         ELSE 'No'
       END AS is_new_york_teacher
```

**Judge:** candidate_correct (high): Query 2 directly returns a single Yes/No answer based on the teacher's New York teaching fellow flag, while Query 1 returns the raw flag and may return multiple rows.


### 5. q8980 `human_resources`
**Question:** List the full name and social security number of the account representative with average performance.

**Evidence:** full name = firstname, lastname; social security number refers to ssn; account representative is a position title; average performance refers to performance = 'Average'

**Gold (old):**
```sql
SELECT T1.firstname, T1.lastname, T1.ssn FROM employee AS T1  INNER JOIN position AS T2  ON T1.positionID = T2.positionID WHERE T1.performance = 'Average'
```
**New label:**
```sql
SELECT e.firstname || ' ' || e.lastname AS full_name, e.ssn
FROM employee e
JOIN position p ON e.positionID = p.positionID
WHERE p.positiontitle = 'Account Representative'
  AND e.performance = 'Average'
```

**Judge:** candidate_correct (high): Query 1 applies both required filters and returns the requested full name and SSN, while Query 2 omits the account representative condition.


### 6. q5461 `sales`
**Question:** List the first name of all the customers whose last name is Chen.

**Evidence:** 

**Gold (old):**
```sql
SELECT FirstName, LastName FROM Customers WHERE LastName = 'Chen'
```
**New label:**
```sql
SELECT FirstName
FROM Customers
WHERE LastName = 'Chen'
```

**Judge:** candidate_correct (high): The question asks only for first names, and Query 2 selects only FirstName, while Query 1 adds an unrequested LastName column.


### 7. q3399 `video_games`
**Question:** What is the least common game genre?

**Evidence:** the least common game genre refers to min(count(genre_id)); genre refers to genre_name

**Gold (old):**
```sql
SELECT T.game_name FROM ( SELECT T2.game_name, COUNT(T2.id) FROM genre AS T1 INNER JOIN game AS T2 ON T1.id = T2.genre_id GROUP BY T2.game_name ORDER BY COUNT(T2.id) ASC LIMIT 1 ) t
```
**New label:**
```sql
SELECT ge.genre_name
FROM genre ge
JOIN game g ON ge.id = g.genre_id
GROUP BY ge.id, ge.genre_name
ORDER BY COUNT(g.id) ASC
LIMIT 1
```

**Judge:** candidate_correct (high): Query 1 returns the genre_name with the minimum number of games, while Query 2 incorrectly returns a game_name.


### 8. q6119 `food_inspection_2`
**Question:** What is the full name of the sanitarian who inspected Amundsen High School on 2010/5/11?

**Evidence:** full name refers to first_name, last_name;  Amundsen High School refers to dba_name = 'AMUNDSEN HIGH SCHOOL'; on 2010/5/11 refers to inspection_date = '2010-05-11'

**Gold (old):**
```sql
SELECT T1.first_name, T1.last_name FROM employee AS T1 INNER JOIN inspection AS T2 ON T1.employee_id = T2.employee_id INNER JOIN establishment AS T3 ON T2.license_no = T3.license_no WHERE T2.inspection_date = '2010-05-11' AND T3.dba_name = 'AMUNDSEN HIGH SCHOOL' AND T1.title = 'Sanitarian'
```
**New label:**
```sql
SELECT e.first_name || ' ' || e.last_name AS full_name
FROM inspection i
JOIN establishment est ON i.license_no = est.license_no
JOIN employee e ON i.employee_id = e.employee_id
WHERE est.dba_name = 'AMUNDSEN HIGH SCHOOL'
  AND i.inspection_date = '2010-05-11'
  AND e.title = 'Sanitarian'
```

**Judge:** candidate_correct (high): Query 1 returns the concatenated full name requested, while Query 2 only returns separate first and last name columns.


### 9. q8648 `chicago_crime`
**Question:** Provide case numbers, aldermen's full names, and district names of the crimes that happened in 0000X N FRANCISCO AVE.

**Evidence:** aldermen's full name refers to alderman_name_suffix, alderman_first_name, alderman_last_name; 0000X N FRANCISCO AVE refers to block = '0000X N FRANCISCO AVE'

**Gold (old):**
```sql
SELECT T2.case_number, T3.alderman_first_name, T3.alderman_last_name, T1.district_name FROM District AS T1 INNER JOIN Crime AS T2 ON T1.district_no = T2.district_no INNER JOIN Ward AS T3 ON T2.ward_no = T3.ward_no WHERE T2.block = '0000X N FRANCISCO AVE' GROUP BY T2.case_number, T3.alderman_first_name, T3.alderman_last_name, T1.district_name
```
**New label:**
```sql
SELECT
    c.case_number,
    TRIM(
        COALESCE(w.alderman_first_name, '') || ' ' ||
        COALESCE(w.alderman_last_name, '') || ' ' ||
        COALESCE(w.alderman_name_suffix, '')
    ) AS alderman_full_name,
    d.district_name
FROM Crime c
JOIN Ward w
    ON c.ward_no = w.ward_no
JOIN District d
    ON c.district_no = d.district_no
WHERE c.block = '0000X N FRANCISCO AVE'
```

**Judge:** candidate_correct (high): Query 1 includes the suffix and concatenates the alderman's full name, while Query 2 omits the suffix and does not return a full name.


### 10. q5148 `address`
**Question:** Calculate the difference between the 2020 population and the 2010 population for the districts represented by Griffin Tim.

**Evidence:** difference = Subtract (population_2020, population_2010)

**Gold (old):**
```sql
SELECT T1.population_2020 - T1.population_2010 FROM zip_data AS T1 INNER JOIN zip_congress AS T2 ON T1.zip_code = T2.zip_code INNER JOIN congress AS T3 ON T2.district = T3.cognress_rep_id WHERE T3.first_name = 'Griffin' AND T3.last_name = 'Tim'
```
**New label:**
```sql
SELECT SUM(zd.population_2020 - zd.population_2010) AS difference
FROM congress AS c
JOIN zip_congress AS zc
  ON zc.district = c.cognress_rep_id
JOIN zip_data AS zd
  ON zd.zip_code = zc.zip_code
WHERE (LOWER(c.first_name) = 'griffin' AND LOWER(c.last_name) = 'tim')
   OR (LOWER(c.first_name) = 'tim' AND LOWER(c.last_name) = 'griffin')
```

**Judge:** candidate_correct (high): Query 1 correctly aggregates the per-zip population differences to the district level, while Query 2 returns unaggregated per-zip differences.


### 11. q9222 `movie_3`
**Question:** How much percentage of the film did Mary Keitel perform more than Angela Witherspoon?

**Evidence:** 'Mary Keitel' AND 'Angela Witherspoon' are full name of actors; full name refers to FirstName, LastName; calculation = DIVIDE(SUBTRACT(SUM('Mary Keitel'), SUM('Angela Witherspoon')), SUM('Angela Witherspoon')) * 100

**Gold (old):**
```sql
SELECT CAST((SUM(IIF(T1.first_name = 'ANGELA' AND T1.last_name = 'WITHERSPOON', 1, 0)) - SUM(IIF(T1.first_name = 'MARY' AND T1.last_name = 'KEITEL', 1, 0))) AS REAL) * 100 / SUM(IIF(T1.first_name = 'MARY' AND T1.last_name = 'KEITEL', 1, 0)) FROM actor AS T1 INNER JOIN film_actor AS T2 ON T1.actor_id = T2.actor_id
```
**New label:**
```sql
SELECT (
    (
        (SELECT COUNT(*)
         FROM film_actor fa
         JOIN actor a ON a.actor_id = fa.actor_id
         WHERE a.first_name = 'MARY' AND a.last_name = 'KEITEL')
        -
        (SELECT COUNT(*)
         FROM film_actor fa
         JOIN actor a ON a.actor_id = fa.actor_id
         WHERE a.first_name = 'ANGELA' AND a.last_name = 'WITHERSPOON')
    ) * 100.0
    /
    (SELECT COUNT(*)
     FROM film_actor fa
     JOIN actor a ON a.actor_id = fa.actor_id
     WHERE a.first_name = 'ANGELA' AND a.last_name = 'WITHERSPOON')
) AS percentage_more
```

**Judge:** candidate_correct (high): Query 1 matches the evidence formula, while Query 2 reverses the numerator and denominator.


### 12. q8884 `cookbook`
**Question:** How many cups of almonds do you need for a chicken pocket sandwich?

**Evidence:** cups is a unit; almonds is a name of an ingredient; chicken pocket sandwich refers to title

**Gold (old):**
```sql
SELECT COUNT(*) FROM Recipe AS T1 INNER JOIN Quantity AS T2 ON T1.recipe_id = T2.recipe_id INNER JOIN Ingredient AS T3 ON T3.ingredient_id = T2.ingredient_id WHERE T1.title = 'Chicken Pocket Sandwich' AND T3.name = 'almonds' AND T2.unit = 'cup(s)'
```
**New label:**
```sql
SELECT SUM(q.max_qty) AS cups_of_almonds
FROM Recipe r
JOIN Quantity q ON q.recipe_id = r.recipe_id
JOIN Ingredient i ON i.ingredient_id = q.ingredient_id
WHERE LOWER(r.title) = 'chicken pocket sandwich'
  AND LOWER(i.name) = 'almonds'
  AND LOWER(q.unit) = 'cup(s)'
```

**Judge:** candidate_correct (high): Query 2 correctly sums the cup quantity of almonds for the Chicken Pocket Sandwich, while Query 1 only counts matching rows.


## Relabeled + evidence fixed


### 13. q5177 `address`
**Question:** What are the zip code for the Senate house?

**Evidence (old):** House of Repsentatives can stand for senate house

**Evidence (new):** Senate house maps to congress.House = 'Senate'; 'House of Repsentatives' is a different house.

**Gold (old):**
```sql
SELECT T2.zip_code FROM congress AS T1 INNER JOIN zip_congress AS T2 ON T1.cognress_rep_id = T2.district WHERE T1.House = 'House of Repsentatives' GROUP BY T2.zip_code
```
**New label:**
```sql
SELECT DISTINCT zc.zip_code
FROM zip_congress zc
JOIN congress c ON zc.district = c.cognress_rep_id
WHERE c.House = 'Senate'
```

**Judge:** candidate_correct (high): Query 1 uses the schema value 'Senate', while Query 2 incorrectly uses 'House of Repsentatives' based on wrong evidence.


### 14. q5245 `beer_factory`
**Question:** Please list the full names of the customers who have purchased at least one root beer produced by AJ Stephans Beverages.

**Evidence (old):** full name = First, Last; customers who have purchased at least one root beer refers to CustomerID > = 1; produced by AJ Stephans Beverages refers to BreweryName = 'AJ Stephans Beverages';

**Evidence (new):** full name = First, Last; customers who have purchased at least one root beer = join transaction on CustomerID and rootbeer on RootBeerID, using DISTINCT for at least one; produced by AJ Stephans Beverages = BreweryName = 'AJ Stephans Beverages'; CustomerID >= 1 is not a purchase condition

**Gold (old):**
```sql
SELECT T1.First, T1.Last FROM customers AS T1 INNER JOIN `transaction` AS T2 ON T1.CustomerID = T2.CustomerID INNER JOIN rootbeer AS T3 ON T2.RootBeerID = T3.RootBeerID INNER JOIN rootbeerbrand AS T4 ON T3.BrandID = T4.BrandID WHERE T4.BreweryName = 'AJ Stephans Beverages'
```
**New label:**
```sql
SELECT DISTINCT c.First || ' ' || c.Last AS FullName
FROM customers c
JOIN "transaction" t ON c.CustomerID = t.CustomerID
JOIN rootbeer r ON t.RootBeerID = r.RootBeerID
JOIN rootbeerbrand b ON r.BrandID = b.BrandID
WHERE b.BreweryName = 'AJ Stephans Beverages'
  AND t.CustomerID >= 1
```

**Judge:** candidate_correct (high): Query 2 correctly returns distinct full names of customers with at least one qualifying purchase, while Query 1 returns duplicate purchase rows and separate name columns.


### 15. q1680 `restaurant`
**Question:** In which regions are there no African food restaurants?

**Evidence (old):** no African food restaurants refers to food_type <> 'african'

**Evidence (new):** no African food restaurants in a region means there is no generalinfo row with food_type = 'african' whose city belongs to that region; use NOT EXISTS over generalinfo joined to geographic by city and region

**Gold (old):**
```sql
SELECT DISTINCT T2.region FROM generalinfo AS T1 INNER JOIN geographic AS T2 ON T1.city = T2.city WHERE T1.food_type != 'african'
```
**New label:**
```sql
SELECT DISTINCT g.region
FROM geographic AS g
WHERE NOT EXISTS (
    SELECT 1
    FROM generalinfo AS gi
    JOIN geographic AS g2
        ON gi.city = g2.city
    WHERE gi.food_type = 'african'
      AND g2.region = g.region
)
```

**Judge:** candidate_correct (high): Query 2 uses NOT EXISTS to exclude regions containing any African restaurant, while Query 1 merely selects regions with non-African restaurants.


### 16. q3736 `college_completion`
**Question:** What is the institution's name of american students within the number of degree-seeking students in the cohort that ranges from 1 to 3?

**Evidence (old):** institution's name refers to chronname; american refers to race = 'Ai'; number of degree-seeking students in the cohort refers to grad_cohort; grad_cohort < = 3;

**Evidence (new):** institution's name refers to chronname; american refers to race = 'Ai'; number of degree-seeking students in the cohort refers to grad_cohort; CAST(grad_cohort AS INTEGER) BETWEEN 1 AND 3

**Gold (old):**
```sql
SELECT DISTINCT T1.chronname FROM institution_details AS T1 INNER JOIN institution_grads AS T2 ON T2.unitid = T1.unitid WHERE T2.grad_cohort BETWEEN 1 AND 3 AND T2.race = 'Ai'
```
**New label:**
```sql
SELECT DISTINCT d.chronname
FROM institution_details d
JOIN institution_grads g ON d.unitid = g.unitid
WHERE g.race = 'Ai'
  AND CAST(g.grad_cohort AS INTEGER) BETWEEN 1 AND 3
```

**Judge:** candidate_correct (high): Query 1 correctly applies the numeric 1–3 range after casting the TEXT grad_cohort column, while Query 2 risks lexicographic comparison; the evidence omits the lower bound and cast.


### 17. q2895 `professional_basketball`
**Question:** List the full name of players who are drafted from round 1 in 1973 but not born in USA.

**Evidence (old):** full name refers to firstName, middleName, lastName; in 1973 refers to year = 1973; not born in USA refers to birthCountry <> 'USA'

**Evidence (new):** full name refers to firstName, middleName, lastName; drafted in 1973 refers to draft.draftYear = 1973; round 1 refers to draft.draftRound = 1; not born in USA refers to players.birthCountry <> 'USA'

**Gold (old):**
```sql
SELECT T1.firstName, T1.middleName, T1.lastName FROM players AS T1 INNER JOIN draft AS T2 ON T1.playerID = T2.playerID WHERE T2.draftRound = 1 AND T1.birthCountry != 'USA' AND T2.draftYear = 1973
```
**New label:**
```sql
SELECT DISTINCT
       p.firstName || ' ' || COALESCE(p.middleName || ' ', '') || p.lastName AS full_name
FROM draft AS d
JOIN players AS p
  ON p.playerID = d.playerID
WHERE d.draftYear = 1973
  AND d.draftRound = 1
  AND p.birthCountry <> 'USA'
```

**Judge:** candidate_correct (high): Query 1 returns a concatenated full name and applies the correct draft-year, draft-round, and birth-country filters; the evidence misstates the year column as year instead of draftYear.


## Judge-written SQL, verified by execution


### 18. q7368 `works_cycles`
**Question:** What is the name of the product with the almost highest review score?

**Evidence:** highest review score refers to Rating = 5;

**Gold (old):**
```sql
SELECT T1.Name FROM Product AS T1 INNER JOIN ProductReview AS T2 ON T1.ProductID = T2.ProductID WHERE T2.Rating = ( SELECT Rating FROM ProductReview ORDER BY Rating DESC LIMIT 1 )
```
**New label:**
```sql
SELECT DISTINCT p.Name
FROM Product AS p
JOIN ProductReview AS pr
  ON pr.ProductID = p.ProductID
WHERE pr.Rating = (
    SELECT MAX(Rating)
    FROM ProductReview
    WHERE Rating < (SELECT MAX(Rating) FROM ProductReview)
)
```

**Judge:** neither_correct (medium): Query1 returns highest-rated products, while Query2 finds the second-highest rating but arbitrarily limits to one product without a specified tie-breaker.


### 19. q3199 `donor`
**Question:** Who is the vendor of the resources needed by the project that had the highest cost of optional tip?

**Evidence:** Highest cost of the optional tip refers to Max(total_price_including_optional_support - total_price_excluding_optional_support);

**Gold (old):**
```sql
SELECT T1.vendor_name FROM resources AS T1 INNER JOIN projects AS T2 ON T1.projectid = T2.projectid ORDER BY T2.total_price_including_optional_support - T2.total_price_including_optional_support DESC LIMIT 1
```
**New label:**
```sql
SELECT DISTINCT T1.vendor_name
FROM resources AS T1
WHERE T1.projectid = (
    SELECT projectid
    FROM projects
    ORDER BY total_price_including_optional_support - total_price_excluding_optional_support DESC
    LIMIT 1
)
```

**Judge:** neither_correct (high): Query 2 orders by the same column minus itself, so it does not rank by optional tip cost; the evidence formula is correct.


### 20. q1085 `talkingdata`
**Question:** How many app users belong to the category of Securities?

**Evidence:** 

**Gold (old):**
```sql
SELECT COUNT(T1.app_id) FROM app_labels AS T1 INNER JOIN label_categories AS T2 ON T2.label_id = T1.label_id WHERE T2.category = 'Securities'
```
**New label:**
```sql
SELECT COUNT(DISTINCT al.app_id) AS user_count
FROM app_labels AS al
JOIN label_categories AS lc
  ON al.label_id = lc.label_id
WHERE lc.category = 'Securities'
```

**Judge:** neither_correct (high): Query 1 overmatches categories containing 'Securities', while Query 2 uses the right exact category but fails to count distinct app users.


### 21. q6847 `retails`
**Question:** List the 5 orders with the highest total price, indicating the delivery date.

**Evidence (old):** order refers to o_orderkey; the highest total price refers to max(o_totalprice); delivery date refers to l_shipdate

**Evidence (new):** order refers to o_orderkey; highest total price refers to o_totalprice (order by descending); delivery date refers to l_shipdate (use MAX(l_shipdate) per order if one date is needed)

**Gold (old):**
```sql
SELECT T1.o_orderkey, T2.l_shipdate FROM orders AS T1 INNER JOIN lineitem AS T2 ON T1.o_orderkey = T2.l_orderkey ORDER BY T1.o_totalprice DESC LIMIT 5
```
**New label:**
```sql
SELECT o.o_orderkey, o.o_totalprice, MAX(l.l_shipdate) AS delivery_date
FROM orders AS o
LEFT JOIN lineitem AS l ON o.o_orderkey = l.l_orderkey
GROUP BY o.o_orderkey, o.o_totalprice
ORDER BY o.o_totalprice DESC
LIMIT 5
```

**Judge:** neither_correct (high): Both queries limit joined lineitem rows, so they can return multiple rows for the same order instead of the 5 distinct orders; the delivery date also needs aggregation per order.


### 22. q2366 `superstore`
**Question:** How many customers in Chicago ordered at least 10 Cardinal EasyOpen D-Ring Binders in a single order?

**Evidence (old):** at least 10 goods refers to Quantity > = 14; Cardinal EasyOpen D-Ring Binders refers to "Product Name"; customers in Chicago refers to City = 'Chicago'

**Evidence (new):** at least 10 goods refers to Quantity >= 10; in a single order refers to grouping by Order ID and summing Quantity per order; Cardinal EasyOpen D-Ring Binders refers to "Product Name"; customers in Chicago refers to City = 'Chicago'

**Gold (old):**
```sql
SELECT COUNT(DISTINCT T1.`Customer ID`) FROM west_superstore AS T1 INNER JOIN people AS T2 ON T1.`Customer ID` = T2.`Customer ID` INNER JOIN product AS T3 ON T3.`Product ID` = T1.`Product ID` WHERE T3.`Product Name` = 'Cardinal EasyOpen D-Ring Binders' AND T2.City = 'Chicago' AND T1.Quantity > 10
```
**New label:**
```sql
WITH all_orders AS (
    SELECT "Order ID", "Customer ID", Region, "Product ID", Quantity
    FROM central_superstore
    UNION ALL
    SELECT "Order ID", "Customer ID", Region, "Product ID", Quantity
    FROM east_superstore
    UNION ALL
    SELECT "Order ID", "Customer ID", Region, "Product ID", Quantity
    FROM south_superstore
    UNION ALL
    SELECT "Order ID", "Customer ID", Region, "Product ID", Quantity
    FROM west_superstore
),
qualifying_orders AS (
    SELECT o."Customer ID", o."Order ID", o.Region
    FROM all_orders o
    JOIN people p
      ON p."Customer ID" = o."Customer ID"
     AND p.Region = o.Region
    JOIN product pr
      ON pr."Product ID" = o."Product ID"
     AND pr.Region = o.Region
    WHERE p.City = 'Chicago'
      AND pr."Product Name" = 'Cardinal EasyOpen D-Ring Binders'
    GROUP BY o."Customer ID", o."Order ID", o.Region
    HAVING SUM(o.Quantity) >= 10
)
SELECT COUNT(DISTINCT "Customer ID") AS customer_count
FROM qualifying_orders
```

**Judge:** neither_correct (high): Query 1 uses the erroneous >=14 threshold, while Query 2 uses >10, only west_superstore, and omits region in joins; the correct threshold is >=10 across all regional tables.


## Gold kept, evidence fixed


### 23. q1464 `synthea`
**Question:** Please provide the dates on which Elly Koss was immunized with the influenza seasonal injectable preservative-free vaccine.

**Evidence (old):** date of immunization refers to immunizations.DATE; immunized with the influenza seasonal injectable preservative-free vaccine refers to immunizations.DESCRIPTION = 'Influenza seasonal injectable preservative free';

**Evidence (new):** date of immunization refers to immunizations.DATE; immunized with the influenza seasonal injectable preservative-free vaccine refers to immunizations.DESCRIPTION = 'Influenza  seasonal  injectable  preservative free';

**Gold (kept):**
```sql
SELECT T2.DATE FROM patients AS T1 INNER JOIN immunizations AS T2 ON T1.patient = T2.PATIENT WHERE T2.DESCRIPTION = 'Influenza  seasonal  injectable  preservative free' AND T1.first = 'Elly' AND T1.last = 'Koss'
```

**Judge:** gold_correct (high): The stored vaccine description contains double spaces, so Query 2 matches the data while Query 1 does not.


### 24. q4730 `disney`
**Question:** Find the estimated inflation rate that was used to adjust the 1995 box office revenue for Disney's films.

**Evidence (old):** DIVIDE(inflation_adjusted_gross, total_gross) as percentage where substr(release_date, length(release_date) - 3, length(release_date)) = '1995';

**Evidence (new):** estimated inflation rate = SUM(inflation_adjusted_gross) / SUM(total_gross) where release_date ends in 1995

**Gold (kept):**
```sql
SELECT SUM(CAST(REPLACE(trim(inflation_adjusted_gross, '$'), ',', '') AS REAL)) / SUM(CAST(REPLACE(trim(total_gross, '$'), ',', '') AS REAL)) FROM movies_total_gross WHERE SUBSTR(release_date, LENGTH(release_date) - 3, LENGTH(release_date)) = '1995' GROUP BY SUBSTR(release_date, LENGTH(release_date) - 3, LENGTH(release_date)) = '1995'
```

**Judge:** gold_correct (high): The question asks for the singular 1995 inflation rate, so the aggregate ratio in Query 1 is correct; Query 2 returns per-film rates instead.


### 25. q2191 `world_development_indicators`
**Question:** How many countries uses the 1968 System of National Accounts methodology?

**Evidence (old):** uses the 1968 System of National Accounts methodology refers to SystemOfNationalAccounts = '1968 System of National Accounts methodology'

**Evidence (new):** uses the 1968 System of National Accounts methodology refers to SystemOfNationalAccounts = 'Country uses the 1968 System of National Accounts methodology.'

**Gold (kept):**
```sql
SELECT COUNT(CountryCode)  FROM Country WHERE SystemOfNationalAccounts = 'Country uses the 1968 System of National Accounts methodology.'
```

**Judge:** gold_correct (high): Query 1 matches the schema’s actual value format, while Query 2 uses the evidence’s incorrect value and returns 0.


### 26. q3027 `shakespeare`
**Question:** Calculate the percentage of paragraphs in all chapters of "All's Well That Ends Well".

**Evidence (old):** "All's Well That Ends Well" refers to Title = 'All's Well That Ends Well'; percentage = divide(sum(paragraphs.id) when Title = 'All's Well That Ends Well', count(paragraphs.id)) as percentage

**Evidence (new):** "All's Well That Ends Well" refers to Title = 'All's Well That Ends Well'; percentage = divide(count(paragraphs.id) when Title = 'All's Well That Ends Well', count(paragraphs.id)) * 100 as percentage

**Gold (kept):**
```sql
SELECT CAST(SUM(IIF(T1.Title = 'All''s Well That Ends Well', 1, 0)) AS REAL) * 100 / COUNT(T3.id) FROM works AS T1 INNER JOIN chapters AS T2 ON T1.id = T2.work_id INNER JOIN paragraphs AS T3 ON T2.id = T3.chapter_id
```

**Judge:** gold_correct (high): Query 1 computes target paragraph count divided by total paragraph count times 100, while Query 2 incorrectly sums paragraph IDs as stated in the flawed evidence.


## Sent to review (removed from train)


### 27. q4183 `simpson_episodes`, reason: correction_unverified: corrected SQL result matches no DeepSeek rollout
**Question:** How many persons were born in New York, USA?
**Evidence:** "New York" is the birth_place; 'USA' is the birth_region
**Gold:**
```sql
SELECT COUNT(name) FROM Person WHERE birth_place = 'New York City' AND birth_country = 'USA';
```
**Judge:** neither_correct: The evidence swaps birth_region and birth_country; the correct query should filter birth_region='New York' and birth_country='USA'.


### 28. q2920 `professional_basketball`, reason: evidence_problem_unfixed
**Question:** State the name of teams ranked first five or more times and lost a league two or more times between 1980 and 2000?
**Evidence:** name of team refers to teams.name; between 1980 and 2000 refers to year between 1980 and 2000; ranked first five or more times refers to count(rank = 1) > = 5; lost a league two or more times refers to lost > 2
**Gold:**
```sql
SELECT T1.name FROM teams AS T1 INNER JOIN series_post AS T2 ON T1.tmID = T2.tmIDLoser AND T1.year = T2.year WHERE T1.rank < 5 AND T2.lgIDLoser > 2 AND T2.year BETWEEN 1980 AND 2000
```
**Judge:** neither_correct: Query1 misuses teams.lost and filters before grouping, while Query2 uses rank<5 and compares lgIDLoser to 2; the evidence's lost>2 mapping is wrong.


### 29. q8493 `mondial_geo`, reason: correction_unverified: corrected SQL result matches no DeepSeek rollout
**Question:** Which country has the widest range of religious practices?
**Evidence:** 
**Gold:**
```sql
SELECT T1.Name FROM country AS T1 INNER JOIN religion AS T2 ON T1.Code = T2.Country GROUP BY T1.Name ORDER BY COUNT(DISTINCT T2.Name) DESC LIMIT 1
```
**Judge:** neither_correct: The queries are equivalent but arbitrarily return one country from a tie; the correct answer should list all countries with the maximum number of distinct religions.


### 30. q2378 `superstore`, reason: correction_unverified: corrected SQL result matches no DeepSeek rollout
**Question:** What percentage do items under the category of 'Furniture' make up the total number of items ordered that are shipped as standard in the West region?
**Evidence:** shipped as standard refers to "Ship Mode" = 'Standard Class'; Region = 'West'; percentage refers to DIVIDE(SUM(Quantity where Category = 'Furniture'), SUM(Quantity)) * 1.0
**Gold:**
```sql
SELECT CAST(SUM(CASE  WHEN T2.Category = 'Furniture' THEN 1 ELSE 0 END) AS REAL) * 100 / SUM(T1.Quantity) FROM west_superstore AS T1 INNER JOIN product AS T2 ON T1.`Product ID` = T2.`Product ID` WHERE T2.Region = 'West' AND T1.`Ship Mode` = 'Standard Class'
```
**Judge:** neither_correct: Query 2 uses the correct quantity ratio but returns a fraction, while the question asks for a percentage; Query 1 counts rows instead of quantities.


### 31. q1030 `computer_student`, reason: correction_unverified: corrected SQL result matches no DeepSeek rollout
**Question:** How many students that are undergoing the pre-phase of qualification have advisors?
**Evidence:** students refers to student = 1 and ; undergoing the phase of pre-qualification refers to inPhase = 'Pre-Quals'; have advisors refers to advisedBy.p_id
**Gold:**
```sql
SELECT COUNT(T1.p_id_dummy) FROM advisedBy AS T1 INNER JOIN person AS T2 ON T1.p_id = T2.p_id WHERE T2.inPhase = 'Pre_Quals' AND T2.student = 1
```
**Judge:** neither_correct: Query 1 uses the wrong phase literal, while Query 2 uses the right phase but counts advisor rows instead of distinct students.
