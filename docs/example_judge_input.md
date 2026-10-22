# Example DeepSeek judge input (train question 5098, `address`)

Gold is Query 1 here; the judge is not told which. Schema shown is the same compact DDL + examples + column notes the 4B model sees.

## System prompt

```text
You audit a text-to-SQL dataset. Some reference SQL queries and hints (evidence) in it are wrong. You are shown a question, the database schema, the evidence, and two candidate SQL queries with their execution results. One of them may be the dataset's reference query; you are not told which.

Decide which query correctly answers the question as literally asked, given the schema and the evidence. Be strict: judge what the question asks, not what an author probably intended. Treat differences in column aliases, extra identifying columns, or rounding as acceptable only if the question does not specify the output. If the question can reasonably be read in more than one way, say so.

Also report whether the evidence itself is wrong or contradicts the schema or the question.

Think it through, then end your answer with a single JSON object on its own line:
{"verdict": "query1_correct" | "query2_correct" | "both_acceptable" | "neither_correct" | "ambiguous_question", "evidence_problem": true | false, "reason": "<one sentence>"}
```

## User message

```text
Database schema:
-- Table: CBSA
CREATE TABLE CBSA
(
    CBSA      INTEGER
            primary key,
    CBSA_name TEXT,
    CBSA_type TEXT
);
--   CBSA: examples [10300, 10380, 10420]; the code of the cbsa officer
--   CBSA_name: examples ['Adrian, MI', 'Aguadilla-Isabela, PR', 'Akron, OH']; the name and the position of the cbsa officer
--   CBSA_type: examples ['Micro', 'Metro']; the office type of the officer

-- Table: alias
CREATE TABLE alias
(
    zip_code INTEGER
            primary key,
    alias    TEXT,
    foreign key (zip_code) references zip_data(zip_code)
);
--   zip_code: examples [501, 544, 601]; the zip code of the alias
--   alias: examples ['Holtsville', 'Adjuntas', 'Aguada']; the alias of the city

-- Table: area_code
CREATE TABLE area_code
(
    zip_code  INTEGER,
    area_code INTEGER,
    primary key (zip_code, area_code),
    foreign key (zip_code) references zip_data(zip_code)
);
--   zip_code: examples [501, 544, 601]; the zip code of the area
--   area_code: examples [631, 787, 939]; the code of the area

-- Table: avoid
CREATE TABLE avoid
(
    zip_code  INTEGER,
    bad_alias TEXT,
    primary key (zip_code, bad_alias),
    foreign key (zip_code) references zip_data(zip_code)
);
--   zip_code: examples [501, 544, 601]; the zip code of the bad alias
--   bad_alias: examples ['Internal Revenue Service', 'Colinas Del Gigante', 'Jard De Adjuntas']; the bad alias

-- Table: congress
CREATE TABLE congress
(
    cognress_rep_id TEXT
            primary key,
    first_name      TEXT,
    last_name       TEXT,
    CID             TEXT,
    party           TEXT,
    state           TEXT,
    abbreviation    TEXT,
    House           TEXT,
    District        INTEGER,
    land_area       REAL,
    foreign key (abbreviation) references state(abbreviation)
);
--   cognress_rep_id: examples ['AK', 'AK-S1', 'AK-S2']; the representative id of congress representatives
--   first_name: examples ['Young', 'Begich', 'Murkowski']; the first name of the congress representative
--   last_name: examples ['Don', 'Mark', 'Lisa']; the last name of the congress representative
--   CID: examples ['N00008091', 'N00009585', 'N00033101']; the unique identifier for the congress representative
--   party: examples ['Republican', 'Democrat', 'Independent']; the party of the representative
--   state: examples ['Alaska', 'Alabama', 'Arkansas']; the state that the representative is from
--   abbreviation: examples ['AK', 'AL', 'AR']; the abbreviation of the state
--   House: examples ['House of Repsentatives', 'Senate']; the house that the representative is from
--   District: examples [1, 2, 3]; the id of the district that the representative represents; commonsense evidence: The state is divided into different districts. The districts under the same state will be numbered uniformly.  'NA' me
--   land_area: examples [571951.26, 570641.0, 6066.83]; the land area of the district

-- Table: country
CREATE TABLE country
(
    zip_code INTEGER,
    county   TEXT,
    state    TEXT,
    primary key (zip_code, county),
    foreign key (zip_code) references zip_data(zip_code),
    foreign key (state) references state(abbreviation)
);
--   zip_code: examples [501, 544, 601]; the zip code of the state in the country
--   county: examples ['SUFFOLK', 'ADJUNTAS', 'AGUADA']; the country
--   state: examples ['NY', 'PR', 'VI']; the state of the country

-- Table: state
CREATE TABLE state
(
    abbreviation TEXT
            primary key,
    name         TEXT
);
--   abbreviation: examples ['AA', 'AE', 'AK']; the abbreviation of the state name
--   name: examples ['Armed Forces Americas', 'Armed Forces Europe', 'Alaska']; the state name

-- Table: zip_congress
CREATE TABLE zip_congress
(
    zip_code INTEGER,
    district TEXT,
    primary key (zip_code, district),
    foreign key (district) references congress(cognress_rep_id),
    foreign key (zip_code) references zip_data(zip_code)
);
--   zip_code: examples [501, 601, 602]; the zip code of the district
--   district: examples ['NY-1', 'PR', 'VI']; the district

-- Table: zip_data
CREATE TABLE zip_data
(
    zip_code                         INTEGER
            primary key,
    city                             TEXT,
    state                            TEXT,
    multi_county                     TEXT,
    type                             TEXT,
    organization                     TEXT,
    time_zone                        TEXT,
    daylight_savings                 TEXT,
    latitude                         REAL,
    longitude                        REAL,
    elevation                        INTEGER,
    state_fips                       INTEGER,
    county_fips                      INTEGER,
    region                           TEXT,
    division                         TEXT,
    population_2020                  INTEGER,
    population_2010                  INTEGER,
    households                       INTEGER,
    avg_house_value                  INTEGER,
    avg_income_per_household         INTEGER,
    persons_per_household            REAL,
    white_population                 INTEGER,
    black_population                 INTEGER,
    hispanic_population              INTEGER,
    asian_population                 INTEGER,
    american_indian_population       INTEGER,
    hawaiian_population              INTEGER,
    other_population                 INTEGER,
    male_population                  INTEGER,
    female_population                INTEGER,
    median_age                       REAL,
    male_median_age                  REAL,
    female_median_age                REAL,
    residential_mailboxes            INTEGER,
    business_mailboxes               INTEGER,
    total_delivery_receptacles       INTEGER,
    businesses                       INTEGER,
    "1st_quarter_payroll"            INTEGER,
    annual_payroll                   INTEGER,
    employees                        INTEGER,
    water_area                       REAL,
    land_area                        REAL,
    single_family_delivery_units     INTEGER,
    multi_family_delivery_units      INTEGER,
    total_beneficiaries              INTEGER,
    retired_workers                  INTEGER,
    disabled_workers                 INTEGER,
    parents_and_widowed              INTEGER,
    spouses                          INTEGER,
    children                         INTEGER,
    over_65                          INTEGER,
    monthly_benefits_all             INTEGER,
    monthly_benefits_retired_workers INTEGER,
    monthly_benefits_widowed         INTEGER,
    CBSA                             INTEGER,
    foreign key (state) references state(abbreviation),
    foreign key (CBSA) references CBSA(CBSA)
);
--   zip_code: examples [501, 544, 601]; the zip code of the postal point
--   city: examples ['Holtsville', 'Adjuntas', 'Aguada']; the city where the postal point locates
--   state: examples ['NY', 'PR', 'VI']; the state of the city
--   multi_county: examples ['No', 'Yes']; whether the country that the city belongs to is multi_country; commonsense evidence: The meaning of multi_country is consisting of or involving multiple countries.
--   type: examples ['Unique Post Office', 'Post Office', 'P.O. Box Only']; the type of the postal point
--   organization: examples ['I R S Service Center', 'Irs Service Center', 'Centro Medico Metropolitano']; the organization to which the postal point belongs; commonsense evidence: 'No data' means the postal point is not affiliated with any organization
--   time_zone: examples ['Eastern', 'Atlantic', 'Central']; the time zone of the postal point location
--   daylight_savings: examples ['Yes', 'No']; whether the location implements daylight savings; commonsense evidence: Daylight saving is the practice of advancing clocks (typically by one hour) during warmer months so that darkness falls at a lat
--   latitude: examples [40.817923, 40.788827, 18.196747]; the latitude of the postal point location
--   longitude: examples [-73.045317, -73.039405, -66.736735]; the longitude of the postal point location
--   elevation: examples [25, 0, 70]; the elevation of the postal point location
--   state_fips: examples [36, 72, 78]; state-level FIPS code
--   county_fips: examples [103, 1, 3]; country-level FIPS code; commonsense evidence: FIPS codes are numbers that uniquely identify geographic areas. The number of digits in FIPS codes varies depending on the level of geography.
--   region: examples ['Northeast', 'South', 'Midwest']; the region where the postal point locates
--   division: examples ['Middle Atlantic', 'New England', 'South Atlantic']; the division of the organization
--   population_2020: examples [0, 11737, 24263]; the population of the residential area in 2020; commonsense evidence: 'No data' means that the postal point is not affiliated with any organization. Or the organization has no division.
--   population_2010: examples [0, 18570, 41520]; the population of the residential area in 2010
--   households: examples [0, 6525, 15002]; the number of the households in the residential area
--   avg_house_value: examples [0, 86200, 86300]; the average house value in the residential area
--   avg_income_per_household: examples [0, 13092, 16358]; the average income per household in the residential area
--   persons_per_household: examples [0.0, 2.84, 2.76]; the number of persons per household residential area
--   white_population: examples [0, 17479, 36828]; the population of white people in the residential area
--   black_population: examples [0, 663, 2860]; the population of black people in the residential area
--   hispanic_population: examples [0, 18486, 41265]; the population of Hispanic people in the residential area
--   asian_population: examples [0, 7, 42]; the population of Asian people in the residential area
--   american_indian_population: examples [0, 113, 291]; the population of American Indian people in the residential area
--   hawaiian_population: examples [0, 10, 32]; the population of Hawaiian people in the residential area
--   other_population: examples [0, 558, 2634]; the population of other races in the residential area
--   male_population: examples [0, 9078, 20396]; the population of males in the residential area
--   female_population: examples [0, 9492, 21124]; the population of females in the residential area
--   median_age: examples [0.0, 35.9, 37.5]; the median age of the residential area; commonsense evidence: gender ratio in the residential area = male_population / female_population if female_population != 0
--   male_median_age: examples [0.0, 34.5, 36.6]; the male median age in the residential area
--   female_median_age: examples [0.0, 37.1, 38.5]; the female median age in the residential area
--   residential_mailboxes: examples [0, 4133, 8791]; the number of residential mailboxes in the residential area
--   business_mailboxes: examples [1, 0, 221]; the number of business mailboxes in the residential area
--   total_delivery_receptacles: examples [1, 0, 5173]; the total number of delivery receptacles
--   businesses: examples [2, 0, 472]; the number of businesses in the residential area
--   1st_quarter_payroll: examples [0, 88685000, 109167000]; the total wages reported in the 1st quarter payroll report of the residential area
--   annual_payroll: examples [0, 376492000, 472633000]; the total wages reported in the annual payroll report of the residential area
--   employees: examples [0, 9127, 18894]; the number of employees in the residential area; commonsense evidence: Employers must submit periodic payroll reports to the Internal Revenue Service and state taxing authority. The report is used by 
--   water_area: examples [0.0, 0.309, 1.71]; the water area of the residential area
--   land_area: examples [0.0, 64.348, 30.621]; the land area of the residential area
--   single_family_delivery_units: examples [0, 2419, 5473]; the number of single-family delivery units in the residential area
--   multi_family_delivery_units: examples [0, 1264, 827]; the number of single-family delivery units in the residential area; commonsense evidence: A single-family unit can be described as a single unit that accommodates only one family or tenant at a time o
--   total_beneficiaries: examples [0, 5135, 16805]; the total number of beneficiaries of the postal service; commonsense evidence: multi-family units are usually under a greater surface area with the capacity to accommodate more than one tenant or mult
--   retired_workers: examples [0, 2940, 12145]; the number of retired workers in the residential area
--   disabled_workers: examples [0, 885, 1835]; the number of disabled workers in the residential area
--   parents_and_widowed: examples [0, 155, 1045]; the number of parents and widowed in the residential area
--   spouses: examples [0, 145, 1085]; the number of spouses in the residential area
--   children: examples [0, 1010, 695]; the number of children in the residential area
--   over_65: examples [0, 3245, 13260]; the number of people whose age is over 65 in the residential area
--   monthly_benefits_all: examples [0, 6137000, 14602000]; all benefit payments by month; commonsense evidence: no. of over_65 can refer to elders. Higher means more elders if the ratio: over_65 / children is higher: the aging is more serious.
--   monthly_benefits_retired_workers: examples [0, 4007000, 10947000]; monthly benefit payments for retired workers; usd
--   monthly_benefits_widowed: examples [0, 185000, 966000]; monthly benefit payments for retired workers
--   CBSA: examples [35620, 38660, 10380]; the code of the cbsa officer

Evidence: "Alabama" is the name

Question: How many counties are there in Alabama?

Query 1:
```sql
SELECT COUNT(T2.county) FROM state AS T1 INNER JOIN country AS T2 ON T1.abbreviation = T2.state WHERE T1.name = 'Alabama'
```
Result 1: 1 rows; first rows: [["1105"]]

Query 2:
```sql
SELECT COUNT(DISTINCT c.county)
FROM country c
JOIN state s ON c.state = s.abbreviation
WHERE s.name = 'Alabama'
```
Result 2: 1 rows; first rows: [["67"]]
```

## Judge output (last part)

```text
The question asks for the number of counties in Alabama. The `country` table can contain multiple rows per county because it is keyed by `(zip_code, county)`, so counting `county` directly overcounts. Query 2 correctly uses `COUNT(DISTINCT c.county)`. The evidence “Alabama” is the name is consistent with `state.name = 'Alabama'` and is not wrong.

{"verdict": "query2_correct", "evidence_problem": false, "reason": "Query 2 counts distinct counties in Alabama, while Query 1 counts country rows and overcounts due to multiple zip codes per county."}
```

Parsed verdict: **candidate_correct**, evidence_problem=False
