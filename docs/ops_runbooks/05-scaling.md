# 5. Scaling

> **Legacy/reference guide (2026-12-26 review).** The examples below describe an earlier OmniPath/Citadel interface or procedure. Verify routes, commands, configuration, and permissions against the exact checkout and running environment before use. This is not a current deployment or capability certification. Start with the [current documentation index](../README.md).


## Horizontal Scaling

The backend is stateless and can be scaled horizontally by increasing the number of replicas in the `deployment.yaml` file. The Horizontal Pod Autoscaler (HPA) is also configured to automatically scale the deployment based on CPU utilization.

## Vertical Scaling

To scale vertically, adjust the `resources` section in the `deployment.yaml` to allocate more CPU or memory to the pods.