"""Small helpers shared by every Onward Lambda function.

Kept deliberately tiny and dependency-free (only boto3, which the Lambda
runtime already provides) so each function stays easy to read in a review.
"""
