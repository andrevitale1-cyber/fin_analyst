import { metadataFor, pageFor, staticParamsFor } from "@/components/PublicAnalysisPage";

export const dynamicParams = false;
export const generateStaticParams = staticParamsFor("quarterly");
export const generateMetadata = metadataFor("quarterly");
export default pageFor("quarterly");
