# G2 FAIL - Sentinel classification audit (internal)

Actual product: baseline 00.01, GENERATION_TIME 2020-07-14T05:19:57.698Z; acquisition 2018-09-27T02:26:52.314Z. STAC created 2022 is a catalogue timestamp, not processing date. GIPP SC and AC version 0280; exact executable version/build not identified from these XML fields.

Actual product metadata lists SRTM endpoint, ESACCI WB v4.0 (150m), LC 2015 v2.0.7 (300m), Snow Condition 2000-2012 v2.0 (500m). These paths are recorded input references; local file content and execution logs were not retrieved.

Historical documentation: official Collection 0 table lists operational baseline 02.08 from 23 May 2018 and 02.09 from 8 October 2018 (CCI classification enhancement). Do not substitute those operational baselines for the actual reprocessed product baseline 00.01. Sen2Cor manual v2.8 change log lists v2.7.0 dated 21 September 2018; this does not prove that processor was used on this product. GIPP 0280 matches v2.8 configuration family, not proof of exact executable version.

Sen2Cor manual v2.8 sections 3.2.1, 3.2.7, 3.2.1 in configuration chapter (pp.13-15,21-22,26): spectral L1C tests generate scene/cloud/snow classifications and cloud probabilities; optional DEM supports terrain/slope/shadow analysis; CCI auxiliary water/land-cover/snow inputs improve classification. Do not treat generated cloud masks as an independent observation.

CCI water v4.0 catalogue lists Envisat ASAR water indicator, Global Forest Change 2000-2012 subset, Global Inland Water. That source list alone does not establish complete independence of all auxiliary inputs from JRC/GEDTM. Independence remains NOT RUN. No input was proven GEDTM- or JRC-derived in this pass, but absence of a name is not proof of absence of dependence.

Sources:
- product_metadata.xml (download URL in provenance.json)
- https://step.esa.int/thirdparties/sen2cor/2.8.0/docs/S2-PDGS-MPC-L2A-SUM-V2.8.pdf
- https://sentinels.copernicus.eu/web/sentinel/sentinel-data-access/sentinel-products/sentinel-2-data-products/collection-0-level-2a
- https://catalogue.ceda.ac.uk/uuid/7e139108035142a9a1ddd96abcdfff36/

Interpretation: 81 class disagreements are diagnostic comparisons, not 81 verified GEDTM errors. Class 5 = not vegetated; no claim of absence of buildings or forest. Cloud/unclassified 55/167=32.9341% remain uncertain. No geometry or water mask applied, no G3 or OSM requests. GEER geometry NOT RUN; only earlier publication JSON available. Shoreline tolerance not established. G2 stays FAIL.
