---
title: Normalization
source: Nexora curated notes
---

# Normalization

The word normalization has different meanings in machine learning and in databases.

## Data normalization in machine learning

In machine learning and statistics, normalization (feature scaling) transforms numeric features onto a comparable scale. Min-max normalization rescales a feature to a fixed range, usually 0 to 1, with x' = (x − min) / (max − min). Standardization (z-score normalization) transforms a feature to have mean 0 and standard deviation 1, with z = (x − mean) / standard deviation.

Normalization is used because features measured on very different scales can distort learning. Distance-based algorithms such as k-nearest neighbours and k-means are dominated by features with large ranges unless the data is scaled. Gradient-descent-based training, including neural networks and logistic regression, usually converges faster and more reliably when features have similar scales. Tree-based models such as decision trees and random forests are generally insensitive to feature scaling.

The scaling parameters (such as the minimum, maximum, mean and standard deviation) should be computed on the training data only and then applied to the test data, to avoid information from the test set leaking into training.

Batch normalization is a related technique inside neural networks that normalizes the activations of a layer during training to stabilize and speed up learning.

## Database normalization

In relational databases, normalization is the process of organizing tables to reduce data redundancy and avoid update, insertion and deletion anomalies. It is described by a series of normal forms. First normal form (1NF) requires atomic values in each column; second normal form (2NF) removes partial dependencies on a composite key; third normal form (3NF) removes transitive dependencies on non-key attributes. Highly normalized designs may need more joins, so some systems deliberately denormalize for read performance.
